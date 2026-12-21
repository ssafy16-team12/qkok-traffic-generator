package main

import (
	"bufio"
	"bytes"
	"context"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode"
	"unicode/utf8"

	"github.com/gorilla/websocket"
)

const stompLimit = 1 << 20

var (
	errMissed        = errors.New("missed_window")
	errStomp         = errors.New("stomp")
	errSocket        = errors.New("websocket")
	errSocketExpired = errors.New("session_expired")
	wsMessageID      = regexp.MustCompile(`^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$`)
	wsWrites         sync.Pool
)

// 소켓당 한 고루틴에서 읽는다. 하트비트와 발화는 같은 쓰기 잠금을 사용한다.
type socket struct {
	ws     *websocket.Conn
	event  int64
	mu     sync.Mutex
	done   chan struct{}
	once   sync.Once
	pulse  time.Duration
	stream *wsStream
	input  *bufio.Reader
}

func openSocket(ctx context.Context, origin string, event int64, token, csrf string) (*socket, error) {
	return dialSTOMP(ctx, origin, event, token, csrf, nil)
}

// 테스트는 전용 인증서를 신뢰한다. 실행 시에는 시스템 신뢰 저장소만 사용한다.
func dialSTOMP(ctx context.Context, origin string, event int64, token, csrf string, roots *x509.CertPool) (*socket, error) {
	match := restOrigin.FindStringSubmatch(origin)
	if match == nil || event <= 0 || !tokenPattern.MatchString(token) || !restCSRF.MatchString(csrf) {
		return nil, errSocket
	}
	if _, err := strconv.ParseUint(match[1], 10, 16); err != nil {
		return nil, errSocket
	}
	dialer := websocket.Dialer{
		HandshakeTimeout: 10 * time.Second,
		Subprotocols:     []string{"v12.stomp"},
		ReadBufferSize:   1024,
		WriteBufferSize:  1024,
		WriteBufferPool:  &wsWrites,
		TLSClientConfig:  &tls.Config{RootCAs: roots, ServerName: "localhost", MinVersion: tls.VersionTLS12},
		NetDialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
			return (&net.Dialer{}).DialContext(ctx, "tcp4", "127.0.0.1:"+match[1])
		},
	}
	host := "localhost:" + match[1]
	headers := http.Header{
		"Origin": {origin},
		"Cookie": {restLoginCookie + "=" + token + "; " + restCSRFCookie + "=" + csrf},
	}
	ws, response, err := dialer.DialContext(ctx, "wss://"+host+"/ws", headers)
	if response != nil && response.Body != nil {
		response.Body.Close()
	}
	if err != nil {
		return nil, errSocket
	}
	stop := context.AfterFunc(ctx, func() { ws.Close() })
	defer stop()
	ws.SetReadLimit(stompLimit)
	stream := &wsStream{ws: ws}
	s := &socket{ws: ws, event: event, done: make(chan struct{}), stream: stream, input: bufio.NewReaderSize(stream, 2048)}
	if ws.Subprotocol() != "v12.stomp" || s.subscribe(host, csrf) != nil || ctx.Err() != nil {
		ws.Close()
		return nil, errStomp
	}
	return s, nil
}

func (s *socket) subscribe(host, csrf string) error {
	ws := s.ws
	deadline := time.Now().Add(10 * time.Second)
	ws.SetWriteDeadline(deadline)
	ws.SetReadDeadline(deadline)
	request := "CONNECT\nhost:" + host + "\naccept-version:1.2\nheart-beat:10000,10000\n" + restCSRFHeader + ":" + csrf + "\n\n\x00"
	if ws.WriteMessage(websocket.TextMessage, []byte(request)) != nil {
		return errStomp
	}
	reply, err := readSTOMP(s.input)
	if err != nil || reply.command != "CONNECTED" || reply.version != "1.2" {
		return errStomp
	}
	if reply.beats == "" {
		reply.beats = "0,0"
	}
	incoming, outgoing, ok := strings.Cut(reply.beats, ",")
	recv, errIn := beatInterval(incoming)
	send, errOut := beatInterval(outgoing)
	if !ok || errIn != nil || errOut != nil {
		return errStomp
	}
	s.stream.timeout, s.pulse = 3*recv, send
	ws.SetReadDeadline(time.Time{})
	for _, sub := range []string{"ack\ndestination:/user/queue/events", "room\ndestination:/topic/events/" + strconv.FormatInt(s.event, 10)} {
		if ws.WriteMessage(websocket.TextMessage, []byte("SUBSCRIBE\nid:"+sub+"\n\n\x00")) != nil {
			return errStomp
		}
	}
	// ROOM_JOINED는 구독별 MESSAGE를 처리하는 상위 계층에서 대조한다.
	return nil
}

func beatInterval(raw string) (time.Duration, error) {
	n, err := strconv.ParseUint(raw, 10, 32)
	if err != nil || len(raw) > 9 {
		return 0, errStomp
	}
	if n == 0 {
		return 0, nil
	}
	return max(10*time.Second, time.Duration(n)*time.Millisecond), nil
}

// WebSocket 메시지 경계와 STOMP 프레임 경계가 다를 수 있다.
type wsStream struct {
	ws      *websocket.Conn
	current io.Reader
	timeout time.Duration
}

func (r *wsStream) Read(p []byte) (int, error) {
	for {
		if r.current == nil {
			if r.timeout > 0 {
				r.ws.SetReadDeadline(time.Now().Add(r.timeout))
			}
			_, next, err := r.ws.NextReader()
			if websocket.IsCloseError(err, 4401) {
				return 0, errSocketExpired
			}
			if err != nil {
				return 0, errSocket
			}
			r.current = next
		}
		n, err := r.current.Read(p)
		if err == io.EOF {
			r.current = nil
			if n == 0 {
				continue
			}
			err = nil
		}
		return n, err
	}
}

type stompFrame struct {
	command, version, beats, subscription string
	body                                  []byte
}

// 큐콕이 사용하는 고정 헤더 값만 읽는다. 본문은 다음 readSTOMP 호출 전까지만 유효하다.
func readSTOMP(r *bufio.Reader) (stompFrame, error) {
	frame := stompFrame{}
	length := -1
	for used := 0; ; {
		line, err := r.ReadSlice('\n')
		if err != nil {
			return frame, err
		}
		line = bytes.TrimSuffix(line[:len(line)-1], []byte("\r"))
		if len(line) == 0 {
			if frame.command == "" {
				continue
			}
			break
		}
		used += len(line)
		if used > 8192 || !utf8.Valid(line) || bytes.IndexAny(line, "\r\x00") >= 0 {
			return frame, errStomp
		}
		if frame.command == "" {
			frame.command = string(line)
			if frame.command != "CONNECTED" && frame.command != "MESSAGE" {
				return frame, errStomp
			}
			continue
		}
		key, val, ok := bytes.Cut(line, []byte(":"))
		if !ok || len(key) == 0 {
			return frame, errStomp
		}
		switch string(key) {
		case "version":
			if len(val) == 0 || frame.version != "" {
				return frame, errStomp
			}
			frame.version = string(val)
		case "heart-beat":
			if len(val) == 0 || frame.beats != "" {
				return frame, errStomp
			}
			frame.beats = string(val)
		case "subscription":
			if len(val) == 0 || frame.subscription != "" {
				return frame, errStomp
			}
			frame.subscription = string(val)
		case "content-length":
			n, err := strconv.ParseUint(string(val), 10, 32)
			if err != nil || length >= 0 || len(val) > 7 || n > stompLimit {
				return frame, errStomp
			}
			length = int(n)
		}
	}
	if length >= 0 {
		var data []byte
		var err error
		if length+1 <= r.Size() {
			data, err = r.Peek(length + 1)
			if err == nil {
				r.Discard(length + 1)
			}
		} else {
			data = make([]byte, length+1)
			_, err = io.ReadFull(r, data)
		}
		if err != nil {
			return frame, err
		}
		if data[length] != 0 {
			return frame, errStomp
		}
		frame.body = data[:length]
	} else {
		for {
			part, err := r.ReadSlice(0)
			if len(frame.body)+len(part) > stompLimit+1 {
				return frame, errStomp
			}
			if err == nil && frame.body == nil {
				frame.body = part[:len(part)-1]
				break
			}
			frame.body = append(frame.body, part...)
			if err == nil {
				frame.body = frame.body[:len(frame.body)-1]
				break
			}
			if err != bufio.ErrBufferFull {
				return frame, err
			}
		}
	}
	return frame, nil
}

func (s *socket) read(ctx context.Context, handle func(subscription string, body []byte) error) error {
	defer s.close()
	stop := context.AfterFunc(ctx, s.close)
	defer stop()
	if s.pulse > 0 {
		go s.heartbeat()
	}
	for {
		frame, err := readSTOMP(s.input)
		if ctx.Err() != nil {
			return ctx.Err()
		}
		if errors.Is(err, errSocketExpired) {
			return errSocketExpired
		}
		if errors.Is(err, errSocket) {
			return errSocket
		}
		if err != nil || frame.command != "MESSAGE" || (frame.subscription != "ack" && frame.subscription != "room") {
			return errStomp
		}
		if err := handle(frame.subscription, frame.body); err != nil {
			return err
		}
	}
}

func (s *socket) heartbeat() {
	t := time.NewTicker(s.pulse)
	defer t.Stop()
	for {
		select {
		case <-s.done:
			return
		case <-t.C:
			if s.write([]byte("\n"), time.Time{}, nil) != nil {
				s.close()
				return
			}
		}
	}
}

func (s *socket) send(id, text string, deadline time.Time, record func() error) error {
	if !wsMessageID.MatchString(id) || strings.TrimSpace(text) == "" || !utf8.ValidString(text) || utf8.RuneCountInString(text) > 500 || strings.IndexFunc(text, func(r rune) bool { return !unicode.IsPrint(r) }) >= 0 || record == nil {
		return errStomp
	}
	body, err := json.Marshal(struct {
		ID   string `json:"clientMsgId"`
		Text string `json:"text"`
	}{id, text})
	if err != nil {
		return errStomp
	}
	frame := fmt.Appendf(nil, "SEND\ndestination:/app/events/%d/chat\ncontent-type:application/json\ncontent-length:%d\n\n", s.event, len(body))
	frame = append(frame, body...)
	return s.write(append(frame, 0), deadline, record)
}

func (s *socket) write(frame []byte, deadline time.Time, record func() error) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	select {
	case <-s.done:
		return errSocket
	default:
	}
	// 발화 시도 기한과 전송 중 소켓 정체 제한은 다르다.
	s.ws.SetWriteDeadline(time.Now().Add(5 * time.Second))
	if record != nil {
		if !time.Now().Before(deadline) {
			return errMissed
		}
		if err := record(); err != nil {
			return err
		}
	}
	if s.ws.WriteMessage(websocket.TextMessage, frame) != nil {
		s.close()
		return errSocket
	}
	return nil
}

func (s *socket) close() {
	s.once.Do(func() {
		close(s.done)
		if s.mu.TryLock() {
			s.ws.SetWriteDeadline(time.Now().Add(100 * time.Millisecond))
			s.ws.WriteMessage(websocket.TextMessage, []byte("UNSUBSCRIBE\nid:ack\n\n\x00UNSUBSCRIBE\nid:room\n\n\x00DISCONNECT\n\n\x00"))
			s.mu.Unlock()
		}
		s.ws.Close()
	})
}
