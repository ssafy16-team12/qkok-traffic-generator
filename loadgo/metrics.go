package main

import (
	"encoding/json"
	"errors"
	"maps"
	"math"
	"reflect"
	"slices"
	"strings"
	"sync"
	"time"
	"unicode"
	"unicode/utf8"
)

// 부하 모드에서는 계정마다 한 번, 촬영 모드에서는 여러 장면에 걸쳐 발화한다.
// 수신자가 달라도 같은 순번의 발신자, 본문, 접수 시각은 일치해야 한다.
type metrics struct {
	eventEnded                             bool
	mu                                     sync.Mutex
	event                                  int64
	limit                                  int
	epoch                                  time.Time
	ended                                  bool
	readers                                map[int64]*metricReader
	ids                                    map[string]*attempt
	virtual                                map[int64]bool // 촬영 시작 전 확정한다. 입장 중인 계정도 외부로 세지 않는다.
	externalDuplicates, externalInversions int
	messages                               map[int64]*metricMessage
	// 본문 바이트까지 같은 최근 16개 배치의 검증 결과만 재사용한다.
	cache                                   map[string][]*metricMessage
	keys                                    [16]string
	next                                    int
	approvals, acks                         []time.Duration
	rejected                                map[string]int
	pending, duplicates, inversions, before int
}

type metricReader struct {
	slot               int
	start              time.Time
	ready              bool
	boundary, previous int64
	early              [][]*metricMessage
	queued             int
	lastSend           time.Time
}

type attempt struct {
	user  int64
	index int
	text  string
	sent  time.Time
	reply *metricReply
}

type metricMessage struct {
	seq, user         int64
	text, acceptedAt  string
	accepted          bool
	sent, first, last time.Duration
	// 사용자 ID와 seq는 희소하므로 등록 순서의 비트 인덱스만 사용한다.
	mask []uint64
	seen int
}

type metricReply struct {
	Type       string  `json:"type"`
	ID         string  `json:"clientMsgId"`
	Seq        int64   `json:"seq"`
	AcceptedAt string  `json:"acceptedAt"`
	Reason     *string `json:"reason"`
	Retry      *int64  `json:"retryAfterSeconds"`
}

type metricEvent struct {
	metricReply
	Room     json.RawMessage `json:"roomId"`
	Boundary *int64          `json:"fromSeq"`
	Items    []struct {
		Seq        int64   `json:"seq"`
		Sender     int64   `json:"userId"`
		Text       *string `json:"text"`
		AcceptedAt string  `json:"acceptedAt"`
	} `json:"items"`
}

func newMetrics(event int64, users int) *metrics {
	return &metrics{
		event: event, limit: users, readers: make(map[int64]*metricReader),
		ids: make(map[string]*attempt), messages: make(map[int64]*metricMessage),
		cache: make(map[string][]*metricMessage), rejected: make(map[string]int),
	}
}

func (m *metrics) start(user int64, now time.Time) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if user < 1 || m.readers[user] != nil || len(m.readers) >= m.limit {
		return
	}
	if len(m.readers) == 0 {
		m.epoch = now
	}
	m.readers[user] = &metricReader{slot: len(m.readers), start: now}
}

func (m *metrics) sent(user int64, id, text string, now time.Time, deadline ...time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	// 다른 연결의 배치 처리 중에 발화 구간을 넘겼으면 시도에도 포함하지 않는다.
	if len(deadline) > 0 && !time.Now().Before(deadline[0]) {
		return errMissed
	}
	r := m.readers[user]
	if m.ended || r == nil || !r.ready || id == "" || m.ids[id] != nil || (!r.lastSend.IsZero() && (m.virtual == nil || now.Sub(r.lastSend) < 1300*time.Millisecond)) {
		return errors.New("구독 승인 또는 중복 발화 오류")
	}
	if !utf8.ValidString(text) || strings.TrimSpace(text) == "" || utf8.RuneCountInString(text) > 500 ||
		strings.IndexFunc(text, func(r rune) bool { return !unicode.IsPrint(r) }) != -1 {
		return errors.New("채팅 형식 오류")
	}
	r.lastSend = now
	m.ids[id] = &attempt{user: user, index: len(m.ids) + 1, text: text, sent: now}
	m.pending++
	return nil
}

func (m *metrics) receive(user int64, subscription string, body []byte, now time.Time) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	r := m.readers[user]
	if m.ended || r == nil {
		return false, errors.New("종료된 행사 또는 등록되지 않은 연결")
	}
	if subscription == "room" {
		if batch, ok := m.cache[string(body)]; ok {
			return false, m.broadcast(r, batch, now)
		}
	}
	var event metricEvent
	if !utf8.Valid(body) || json.Unmarshal(body, &event) != nil {
		return false, errors.New("큐콕 이벤트 형식 오류")
	}
	if len(event.Room) > 0 || event.Type == "CHAT_BATCH" || event.Type == "ROOM_JOINED" {
		var room int64
		if json.Unmarshal(event.Room, &room) != nil || room < 1 || room != m.event {
			return false, errors.New("행사 번호 불일치")
		}
	}
	switch subscription {
	case "ack":
		if event.Type == "ROOM_JOINED" {
			if r.ready || event.Boundary == nil || *event.Boundary < 0 {
				return false, errors.New("구독 승인 경계 오류")
			}
			r.ready, r.boundary = true, *event.Boundary
			m.approvals = append(m.approvals, now.Sub(r.start))
			for _, batch := range r.early {
				m.observe(r, batch, now.Sub(m.epoch))
			}
			r.early = nil
			return true, nil
		}
		if event.Type == "ROOM_JOIN_FAILED" {
			return false, errors.New("방 구독 실패")
		}
		return false, m.personal(user, r, &event.metricReply, now)
	case "room":
		switch {
		case event.Type == "EVENT_ENDED":
			m.eventEnded = true
			m.ended = true
			return false, errors.New("행사 종료")
		case strings.HasPrefix(event.Type, "GIVEAWAY_"):
			return false, nil
		case event.Type != "CHAT_BATCH" || len(event.Items) < 1 || len(event.Items) > 500:
			return false, errors.New("방 전파 형식 오류")
		}
		batch := make([]*metricMessage, 0, len(event.Items))
		for _, item := range event.Items {
			if item.Text == nil {
				return false, errors.New("채팅 배치 본문 오류")
			}
			msg, err := m.match(item.Seq, item.Sender, *item.Text, item.AcceptedAt)
			if err != nil {
				return false, err
			}
			batch = append(batch, msg)
		}
		delete(m.cache, m.keys[m.next])
		m.keys[m.next] = string(body)
		m.cache[m.keys[m.next]] = batch
		m.next = (m.next + 1) % len(m.keys)
		return false, m.broadcast(r, batch, now)
	default:
		return false, errors.New("알 수 없는 구독")
	}
}

func (m *metrics) match(seq, user int64, text, at string) (*metricMessage, error) {
	if msg := m.messages[seq]; msg != nil {
		if msg.user != user || msg.text != text || msg.acceptedAt != at {
			return nil, errors.New("동일 순번의 발신자·본문·접수 시각 불일치")
		}
		return msg, nil
	}
	if _, err := time.Parse(time.RFC3339Nano, at); err != nil || seq < 1 || user < 1 {
		return nil, errors.New("채팅 순번·발신자·접수 시각 오류")
	}
	msg := &metricMessage{seq: seq, user: user, text: text, acceptedAt: at}
	m.messages[seq] = msg
	return msg, nil
}

func (m *metrics) personal(user int64, r *metricReader, reply *metricReply, now time.Time) error {
	a := m.ids[reply.ID]
	if !r.ready || a == nil || a.user != user {
		return errors.New("개인 응답 식별자 오류")
	}
	if a.reply != nil {
		if !reflect.DeepEqual(a.reply, reply) {
			return errors.New("동일 발화의 개인 응답 불일치")
		}
		return nil
	}
	switch reply.Type {
	case "CHAT_ACCEPTED":
		if reply.Seq <= r.boundary {
			return errors.New("승인 경계 이전의 접수 응답")
		}
		msg, err := m.match(reply.Seq, user, a.text, reply.AcceptedAt)
		if err != nil {
			return err
		}
		if msg.accepted {
			return errors.New("중복 접수 순번")
		}
		msg.accepted, msg.sent = true, a.sent.Sub(m.epoch)
		m.acks = append(m.acks, now.Sub(a.sent))
	case "CHAT_REJECTED":
		if reply.Reason == nil {
			return errors.New("거절 사유 누락")
		}
		reason := *reply.Reason
		switch reason {
		case "RATE_LIMITED":
			if reply.Retry == nil || *reply.Retry < 0 {
				return errors.New("재전송 대기 시간 오류")
			}
		case "NOT_JOINED", "EVENT_NOT_LIVE":
			m.ended = true
		case "TOO_LONG", "TEMPORARILY_UNAVAILABLE", "INVALID_REQUEST":
		default:
			reason = "UNKNOWN"
		}
		m.rejected[reason]++
	default:
		return errors.New("개인 응답 형식 오류")
	}
	a.reply = reply
	m.pending--
	if m.ended {
		return errors.New("행사 종료 또는 참여 권한 상실")
	}
	return nil
}

func (m *metrics) broadcast(r *metricReader, batch []*metricMessage, now time.Time) error {
	if !r.ready {
		if r.queued+len(batch) > 5000 {
			return errors.New("구독 승인 대기 한도 초과")
		}
		r.early = append(r.early, batch)
		r.queued += len(batch)
		return nil
	}
	m.observe(r, batch, now.Sub(m.epoch))
	return nil
}

func (m *metrics) observe(r *metricReader, batch []*metricMessage, at time.Duration) {
	word, bit := r.slot/64, uint64(1)<<(r.slot%64)
	for _, msg := range batch {
		if msg.seq <= r.boundary {
			m.before++
			continue
		}
		if msg.mask == nil {
			msg.mask = make([]uint64, (m.limit+63)/64)
		}
		if msg.mask[word]&bit != 0 {
			if m.virtual != nil && !m.virtual[msg.user] {
				m.externalDuplicates++
			} else {
				m.duplicates++
			}
			continue
		}
		if msg.seq < r.previous {
			if m.virtual != nil && !m.virtual[msg.user] {
				m.externalInversions++
			} else {
				m.inversions++
			}
		}
		r.previous = msg.seq
		msg.mask[word] |= bit
		// 여러 연결의 수신 시각과 잠금 획득 순서가 다를 수 있다.
		if msg.seen == 0 || at < msg.first {
			msg.first = at
		}
		if msg.seen == 0 || at > msg.last {
			msg.last = at
		}
		msg.seen++
	}
}

func (m *metrics) report() map[string]any { return m.snapshot(false) }

// 촬영 파이프의 접수 시각은 내 질문 API 대조용이다. 보고서에는 넣지 않는다.
func (m *metrics) snapshot(details bool) map[string]any {
	m.mu.Lock()
	defer m.mu.Unlock()
	var first, all []time.Duration
	received, unmatched := 0, 0
	external, seen, expected := 0, 0, 0
	senders := map[int64]bool{}
	var boundaries []int64
	if m.virtual != nil {
		for _, r := range m.readers {
			if r.ready {
				boundaries = append(boundaries, r.boundary)
			}
		}
		slices.Sort(boundaries)
	}
	for _, msg := range m.messages {
		if msg.seen == 0 {
			continue
		}
		if m.virtual != nil && !m.virtual[msg.user] {
			external++
			seen += msg.seen
			senders[msg.user] = true
			idx, _ := slices.BinarySearch(boundaries, msg.seq)
			expected += idx
			continue
		}
		if !msg.accepted {
			unmatched++
			continue
		}
		received += msg.seen
		first = append(first, msg.first-msg.sent)
		if msg.seen == len(m.approvals) {
			all = append(all, msg.last-msg.sent)
		}
	}
	result := map[string]any{
		"started": len(m.readers), "approved": len(m.approvals),
		"sent": len(m.ids), "accepted": len(m.acks),
		"rejected": maps.Clone(m.rejected), "unconfirmed": m.pending,
		"received": received, "missing": len(m.approvals)*len(m.acks) - received,
		"duplicates": m.duplicates, "out_of_order": m.inversions,
		"before_boundary": m.before, "unmatched_sequences": unmatched,
		"entry_ms": distribution(m.approvals), "ack_ms": distribution(m.acks),
		"first_ms": distribution(first), "all_ms": distribution(all),
	}
	if m.virtual != nil {
		result["external"] = external
		result["event_ended"] = m.eventEnded
		result["external_senders"] = len(senders)
		result["received_external"] = seen
		result["missing_external"] = expected - seen
		result["external_duplicates"] = m.externalDuplicates
		result["external_out_of_order"] = m.externalInversions
		if details {
			accepted := make(map[int]string)
			for _, a := range m.ids {
				if a.reply != nil && a.reply.Type == "CHAT_ACCEPTED" {
					accepted[a.index] = a.reply.AcceptedAt
				}
			}
			result["accepted_at"] = accepted
		}
	}
	return result
}

// Python distribution과 동일한 nearest-rank 밀리초 분포다. 표본이 없으면 null이다.
func distribution(samples []time.Duration) map[string]any {
	ordered := slices.Clone(samples)
	slices.Sort(ordered)
	result := map[string]any{"n": len(ordered), "p50": nil, "p95": nil, "p99": nil, "p100": nil}
	if len(ordered) > 0 {
		for key, p := range map[string]int{"p50": 50, "p95": 95, "p99": 99, "p100": 100} {
			rank := (len(ordered)*p + 99) / 100
			result[key] = math.RoundToEven(float64(ordered[rank-1])/1000) / 1000
		}
	}
	return result
}
