package main

import (
	"fmt"
	"math"
	"strings"
	"sync"
	"testing"
	"time"
)

const (
	metricsJoin    = `{"type":"ROOM_JOINED","roomId":7,"fromSeq":3}`
	metricsStamp   = "2026-12-20T01:02:03.123456Z"
	metricsPrivate = "표시금지"
)

func metricItem(seq int64) string {
	return fmt.Sprintf(`{"userId":11,"seq":%d,"text":"%s","acceptedAt":"%s"}`, seq, metricsPrivate, metricsStamp)
}

func metricBatch(seqs ...int64) string {
	var items []string
	for _, seq := range seqs {
		items = append(items, metricItem(seq))
	}
	return `{"type":"CHAT_BATCH","roomId":7,"items":[` + strings.Join(items, ",") + "]}"
}

func metricAccept(seq int64) string {
	return fmt.Sprintf(`{"type":"CHAT_ACCEPTED","acceptedAt":"%s","clientMsgId":"attempt","seq":%d}`, metricsStamp, seq)
}

func metricFeed(t *testing.T, m *metrics, user int64, sub, body string, at time.Time, joined bool) {
	t.Helper()
	if ok, err := m.receive(user, sub, []byte(body), at); err != nil || ok != joined {
		t.Errorf("승인 %t, 오류 %v", ok, err)
	}
}

func metricFail(t *testing.T, m *metrics, user int64, sub, body string) {
	t.Helper()
	if ok, err := m.receive(user, sub, []byte(body), time.Now()); ok || err == nil || strings.Contains(err.Error(), metricsPrivate) {
		t.Fatalf("실패 판정 또는 비밀값 보호 실패")
	}
}

func TestMetricEarlyBatchAndPersonalAck(t *testing.T) {
	m := newMetrics(7, 2)
	tm := time.Now()
	m.start(11, tm)
	m.start(12, tm)
	if m.sent(11, "attempt", metricsPrivate, tm) == nil {
		t.Fatal("승인 전 발화")
	}
	metricFeed(t, m, 11, "ack", metricsJoin, tm, true)
	if err := m.sent(11, "attempt", metricsPrivate, tm); err != nil {
		t.Fatal(err)
	}
	metricFeed(t, m, 12, "room", metricBatch(3, 4), tm, false)
	metricFeed(t, m, 12, "ack", metricsJoin, tm.Add(time.Millisecond), true)
	if m.sent(11, "other", metricsPrivate, tm) == nil || m.sent(12, "attempt", metricsPrivate, tm) == nil {
		t.Fatal("중복 발화")
	}
	metricFail(t, m, 12, "ack", metricAccept(4))
	report := m.report()
	if report["unmatched_sequences"] != 1 || report["unconfirmed"] != 1 || report["before_boundary"] != 1 {
		t.Fatal(report)
	}
	for range 2 {
		metricFeed(t, m, 11, "ack", metricAccept(4), tm.Add(2*time.Millisecond), false)
	}
	report = m.report()
	if report["accepted"] != 1 || report["missing"] != 1 || report["all_ms"].(map[string]any)["n"] != 0 {
		t.Fatal(report)
	}
	metricFail(t, m, 11, "ack", metricAccept(5))
	for range 2 {
		metricFeed(t, m, 11, "room", metricBatch(3, 4), tm.Add(3*time.Millisecond), false)
	}
	report = m.report()
	for k, want := range map[string]int{"approved": 2, "sent": 1, "accepted": 1, "received": 2, "duplicates": 1, "missing": 0, "unmatched_sequences": 0, "out_of_order": 0, "before_boundary": 3, "unconfirmed": 0} {
		if report[k] != want {
			t.Fatalf("%s = %v", k, report[k])
		}
	}
	for k, want := range map[string]float64{"ack_ms": 2, "first_ms": 1, "all_ms": 3} {
		if report[k].(map[string]any)["p95"] != want {
			t.Fatal(report[k])
		}
	}
	if strings.Contains(fmt.Sprint(report), metricsPrivate) {
		t.Fatal("원문 노출")
	}
}

func TestMetricStrictBatchCacheAndOrder(t *testing.T) {
	tm := time.Now()
	m := newMetrics(7, 1)
	m.start(11, tm)
	metricFeed(t, m, 11, "ack", metricsJoin, tm, true)
	first := metricBatch(5, 4)
	metricFeed(t, m, 11, "room", first, tm, false)
	metricFail(t, m, 11, "ack", first)
	for _, changed := range []string{
		strings.Replace(first, metricsPrivate, "다른 본문", 1),
		strings.Replace(first, metricsStamp, "2026-12-21T00:00:00Z", 1),
		strings.Replace(first, `"userId":11`, `"userId":12`, 1),
	} {
		metricFail(t, m, 11, "room", changed)
	}
	for seq := int64(6); seq < 22; seq++ {
		metricFeed(t, m, 11, "room", metricBatch(seq), tm, false)
	}
	if len(m.cache) != 16 || m.cache[first] != nil {
		t.Fatal("배치 캐시 상한 오류")
	}
	metricFeed(t, m, 11, "room", first, tm, false)
	got := m.report()
	if got["out_of_order"] != 1 || got["duplicates"] != 2 || got["unmatched_sequences"] != 18 {
		t.Fatal(got)
	}
}

func TestMetricValidationAndStop(t *testing.T) {
	tm := time.Now()
	m := newMetrics(7, 1)
	m.start(11, tm)
	for _, invalid := range []string{
		`{"type":"ROOM_JOINED","roomId":7}`, `{"type":"ROOM_JOINED","roomId":7,"fromSeq":true}`,
		`{"type":"ROOM_JOIN_FAILED","roomId":7}`, strings.Replace(metricsJoin, "7", "6", 1),
	} {
		metricFail(t, m, 11, "ack", invalid)
	}
	for _, invalid := range []string{
		metricsJoin, metricBatch(), metricBatch(0), strings.Replace(metricBatch(6), metricsStamp, "2026-01-01", 1),
		strings.Replace(metricBatch(4), `"text"`, `"bad"`, 1), metricBatch(make([]int64, 501)...),
		`{"type":"CHAT_BATCH","roomId":7,"items":[{"seq":1,"userId":false,"acceptedAt":"표시금지"}]}`,
		`{"type":"EVENT_ENDED","roomId":8}`, `{"type":"표시금지"`,
	} {
		metricFail(t, m, 11, "room", invalid)
	}
	metricFail(t, m, 11, "other", metricsJoin)
	metricFeed(t, m, 11, "ack", metricsJoin, tm, true)
	metricFail(t, m, 11, "ack", metricsJoin)
	if err := m.sent(11, "attempt", metricsPrivate, tm); err != nil {
		t.Fatal(err)
	}
	metricFail(t, m, 11, "ack", metricAccept(3))
	metricFeed(t, m, 11, "room", `{"type":"GIVEAWAY_OPENED"}`, tm, false)
	metricFail(t, m, 11, "room", `{"type":"EVENT_ENDED"}`)
	metricFail(t, m, 11, "ack", metricAccept(4))
}

func TestMetricRejection(t *testing.T) {
	for _, reason := range []string{"RATE_LIMITED", "EVENT_NOT_LIVE", "NOT_JOINED", metricsPrivate} {
		m := newMetrics(7, 1)
		tm := time.Now()
		m.start(11, tm)
		metricFeed(t, m, 11, "ack", metricsJoin, tm, true)
		if err := m.sent(11, "attempt", metricsPrivate, tm); err != nil {
			t.Fatal(err)
		}
		body := fmt.Sprintf(`{"type":"CHAT_REJECTED","clientMsgId":"attempt","reason":"%s","retryAfterSeconds":0}`, reason)
		if reason == "RATE_LIMITED" {
			metricFail(t, m, 11, "ack", strings.Replace(body, "Seconds\":0", "Seconds\":-1", 1))
		}
		if reason == "EVENT_NOT_LIVE" || reason == "NOT_JOINED" {
			metricFail(t, m, 11, "ack", body)
		} else {
			metricFeed(t, m, 11, "ack", body, tm, false)
		}
		if reason == metricsPrivate {
			reason = "UNKNOWN"
		}
		got := m.report()
		if got["rejected"].(map[string]int)[reason] != 1 || got["unconfirmed"] != 0 || strings.Contains(fmt.Sprint(got), metricsPrivate) {
			t.Fatal("거절 집계 오류")
		}
	}
}

func TestMetricsConcurrentSubscribers(t *testing.T) {
	const n = 257
	m := newMetrics(7, n)
	tm := time.Now()
	start := make(chan struct{})
	var wg sync.WaitGroup
	body := []byte(metricBatch(math.MaxInt64))
	for i := range n {
		wg.Go(func() {
			id := int64(11 + i)
			m.start(id, tm)
			metricFeed(t, m, id, "ack", metricsJoin, tm, true)
			<-start
			if i == 0 {
				if err := m.sent(id, "attempt", metricsPrivate, tm); err != nil {
					t.Error(err)
					return
				}
				metricFeed(t, m, id, "ack", metricAccept(math.MaxInt64), tm, false)
			}
			if _, err := m.receive(id, "room", body, tm.Add(time.Duration(n-i)*time.Millisecond)); err != nil {
				t.Error(err)
			}
		})
	}
	close(start)
	wg.Wait()
	got := m.report()
	if got["received"] != n || got["duplicates"] != 0 || got["missing"] != 0 || got["first_ms"].(map[string]any)["p50"] != 1.0 || got["all_ms"].(map[string]any)["p50"] != float64(n) {
		t.Fatal(got)
	}
}

func TestMetricDistribution(t *testing.T) {
	if distribution(nil)["p99"] != nil {
		t.Fatal("미관측")
	}
	var samples []time.Duration
	for n := 100; n > 0; n-- {
		samples = append(samples, time.Duration(n)*time.Millisecond)
	}
	got := distribution(samples)
	if got["p95"] != 95.0 || got["p99"] != 99.0 || got["p100"] != 100.0 || samples[0] != 100*time.Millisecond {
		t.Fatal(got)
	}
}

func TestMetricDeadlineAndCacheOwnership(t *testing.T) {
	m := newMetrics(7, 1)
	now := time.Now()
	m.start(11, now)
	metricFeed(t, m, 11, "ack", metricsJoin, now, true)
	if err := m.sent(11, "key", metricsPrivate, now, now); err != errMissed {
		t.Fatal("발화 기한 검사 누락")
	}
	body := []byte(metricBatch(4))
	if _, err := m.receive(11, "room", body, now); err != nil {
		t.Fatal(err)
	}
	clear(body)
	if m.cache[metricBatch(4)] == nil {
		t.Fatal("원본 버퍼 재사용으로 캐시 변경")
	}
	got := m.report()
	if got["started"] != 1 || got["sent"] != 0 || got["unconfirmed"] != 0 {
		t.Fatal(got)
	}
}

func TestFilmMixedAndRepeated(t *testing.T) {
	m := newMetrics(7, 2)
	m.virtual = map[int64]bool{11: true, 12: true}
	tm := time.Now()
	for _, id := range []int64{11, 12} {
		m.start(id, tm)
	}
	external := strings.ReplaceAll(metricBatch(4, 5), `"userId":11`, `"userId":13`)
	metricFeed(t, m, 11, "room", external, tm, false)
	metricFeed(t, m, 11, "ack", metricsJoin, tm, true)
	metricFeed(t, m, 12, "ack", strings.Replace(metricsJoin, ":3", ":4", 1), tm, true)
	if m.report()["missing_external"] != 1 {
		t.Fatal(m.report())
	}
	metricFeed(t, m, 12, "room", external, tm, false)
	if m.sent(11, "attempt", metricsPrivate, tm) != nil || m.sent(11, "early", metricsPrivate, tm.Add(time.Second)) == nil || m.sent(11, "again", metricsPrivate, tm.Add(2*time.Second)) != nil {
		t.Fatal("재발화 간격")
	}
	metricFail(t, m, 12, "ack", metricAccept(6))
	metricFeed(t, m, 11, "ack", strings.Replace(metricAccept(7), "attempt", "again", 1), tm.Add(3*time.Second), false)
	metricFeed(t, m, 11, "ack", metricAccept(6), tm.Add(4*time.Second), false)
	for _, id := range []int64{11, 12} {
		metricFeed(t, m, id, "room", metricBatch(6, 7), tm.Add(5*time.Second), false)
	}
	r := m.report()
	if r["received"] != 4 || r["external"] != 2 || r["received_external"] != 3 || r["missing_external"] != 0 || r["accepted"] != 2 || r["accepted_at"] != nil || m.snapshot(true)["accepted_at"].(map[int]string)[2] != metricsStamp {
		t.Fatal(r)
	}
	metricFeed(t, m, 11, "room", external, tm, false)
	if m.report()["external_duplicates"] != 2 {
		t.Fatal(m.report())
	}
}
