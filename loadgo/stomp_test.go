package main

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/gorilla/websocket"
)

const testConnected = "CONNECTED\r\nversion:1.2\r\nheart-beat:10000,10000\r\n\r\n\x00"

func stompFixture(t *testing.T, reply string, after func(*websocket.Conn)) *api {
	t.Helper()
	finished := make(chan struct{})
	a := restFixture(t, func(w http.ResponseWriter, r *http.Request) {
		defer close(finished)
		cookie, err := r.Cookie(restLoginCookie)
		csrf, other := r.Cookie(restCSRFCookie)
		if r.URL.String() != "/ws" || r.Header.Get("Origin") != "https://"+r.Host || r.TLS.ServerName != "localhost" || err != nil || other != nil || cookie.Value != "test.jwt.value" || csrf.Value != "mock_csrf" || len(r.Cookies()) != 2 {
			t.Error("WebSocket 출처 또는 사용자 쿠키 계약 위반")
			return
		}
		u := websocket.Upgrader{Subprotocols: []string{"v12.stomp"}}
		ws, err := u.Upgrade(w, r, nil)
		if err != nil {
			t.Error("WebSocket 전환 실패")
			return
		}
		defer ws.Close()
		ws.SetReadDeadline(time.Now().Add(3 * time.Second))
		want := "CONNECT\nhost:" + r.Host + "\naccept-version:1.2\nheart-beat:10000,10000\nX-XSRF-TOKEN:mock_csrf\n\n\x00"
		_, msg, err := ws.ReadMessage()
		if err != nil || string(msg) != want {
			t.Error("CONNECT 형식 오류")
			return
		}
		if ws.WriteMessage(websocket.TextMessage, []byte(reply)) != nil || after == nil {
			return
		}
		for _, sub := range []string{"ack\ndestination:/user/queue/events", "room\ndestination:/topic/events/8"} {
			_, msg, err := ws.ReadMessage()
			if err != nil || string(msg) != "SUBSCRIBE\nid:"+sub+"\n\n\x00" {
				t.Error("SUBSCRIBE 형식 오류")
				return
			}
		}
		after(ws)
	})
	t.Cleanup(func() {
		select {
		case <-finished:
		case <-time.After(4 * time.Second):
			t.Error("모의 소켓 정리 실패")
		}
	})
	return a
}

func fixtureSocket(t *testing.T, a *api) (*socket, error) {
	t.Helper()
	roots := a.client.Transport.(*http.Transport).TLSClientConfig.RootCAs
	return dialSTOMP(t.Context(), a.origin, 8, "test.jwt.value", "mock_csrf", roots)
}

func TestSTOMPTLSAndFrames(t *testing.T) {
	// 시스템 프록시가 있더라도 루프백에만 직접 연결한다.
	t.Setenv("HTTPS_PROXY", "http://127.0.0.1:1")
	id, text := messageID(), "한글 🙌"
	a := stompFixture(t, testConnected, func(ws *websocket.Conn) {
		_, msg, err := ws.ReadMessage()
		if err != nil {
			t.Error("SEND 누락")
			return
		}
		header, body, ok := strings.Cut(string(msg), "\n\n")
		var data map[string]string
		if !ok || !strings.HasSuffix(body, "\x00") || header != fmt.Sprintf("SEND\ndestination:/app/events/8/chat\ncontent-type:application/json\ncontent-length:%d", len(body)-1) ||
			json.Unmarshal([]byte(body[:len(body)-1]), &data) != nil || len(data) != 2 || data["clientMsgId"] != id || data["text"] != text {
			t.Error("채팅 형식 또는 필드 오류")
			return
		}
		_, beat, err := ws.ReadMessage()
		if err != nil || string(beat) != "\n" {
			t.Error("하트비트 누락")
			return
		}
		// 첫 본문은 UTF-8 중간에서 분할하고 두 번째 MESSAGE는 이어 붙인다.
		frame := "\nMESSAGE\nsubscription:ack\ncontent-length:6\n\n접수\x00MESSAGE\r\nsubscription:room\r\n\r\n전파\x00"
		cut := strings.Index(frame, "접") + 1
		ws.WriteMessage(websocket.BinaryMessage, []byte(frame[:cut]))
		ws.WriteMessage(websocket.BinaryMessage, []byte(frame[cut:]))
	})
	s, err := fixtureSocket(t, a)
	if err != nil {
		t.Fatal(err)
	}
	defer s.close()
	if s.pulse != 10*time.Second || s.stream.timeout != 30*time.Second {
		t.Fatal("협상 주기 불일치")
	}
	s.pulse = 5 * time.Millisecond
	recorded := 0
	record := func() error { recorded++; return nil }
	for _, invalid := range []string{"", "\n", "a\x00", strings.Repeat("가", 501)} {
		if s.send(id, invalid, time.Now().Add(time.Second), record) == nil {
			t.Fatal("잘못된 본문 허용")
		}
	}
	denied := errors.New("발화 금지")
	if err := s.send(id, text, time.Now().Add(time.Second), func() error { return denied }); !errors.Is(err, denied) {
		t.Fatal(err)
	}
	if err := s.send(id, text, time.Now().Add(time.Second), record); err != nil || recorded != 1 {
		t.Fatal("발화 집계 오류")
	}
	stop := errors.New("두 메시지 확인")
	var got []string
	err = s.read(t.Context(), func(sub string, body []byte) error {
		got = append(got, sub+"="+string(body))
		if len(got) == 2 {
			return stop
		}
		return nil
	})
	if err != stop || strings.Join(got, "|") != "ack=접수|room=전파" {
		t.Fatal("분할 수신 또는 처리 중단 오류")
	}
}

func TestSTOMPDeadlineAndCancel(t *testing.T) {
	a := stompFixture(t, testConnected, func(ws *websocket.Conn) {
		for {
			_, p, err := ws.ReadMessage()
			if err != nil {
				return
			}
			if strings.HasPrefix(string(p), "SEND") {
				t.Error("기한 지난 발화")
			}
		}
	})
	s, err := fixtureSocket(t, a)
	if err != nil {
		t.Fatal(err)
	}
	defer s.close()
	s.mu.Lock()
	deadline := time.Now().Add(10 * time.Millisecond)
	result := make(chan error, 1)
	go func() {
		result <- s.send(messageID(), "응답", deadline, func() error { t.Error("기한 후 집계"); return nil })
	}()
	time.Sleep(time.Until(deadline))
	s.mu.Unlock()
	if err := <-result; err != errMissed {
		t.Fatal("잠금 후 기한 미확인")
	}
	ctx, cancel := context.WithCancel(t.Context())
	go func() { result <- s.read(ctx, func(string, []byte) error { return nil }) }()
	cancel()
	select {
	case err := <-result:
		if !errors.Is(err, context.Canceled) {
			t.Fatal(err)
		}
	case <-time.After(time.Second):
		t.Fatal("취소 뒤 수신 대기 지속")
	}
	var group sync.WaitGroup
	for range 8 {
		group.Go(s.close)
	}
	group.Wait()
	if err := s.send(messageID(), "안녕", time.Now().Add(time.Second), func() error { t.Error("종료 후 집계"); return nil }); err == nil {
		t.Fatal("종료 후 전송")
	}
}

func TestSTOMPRejectsHandshake(t *testing.T) {
	for _, reply := range []string{"ERROR\nmessage:private\n\nprivate\x00", "CONNECTED\nversion:1.1\n\n\x00", "CONNECTED\nversion:1.2\nheart-beat:-1,42\n\n\x00"} {
		s, err := fixtureSocket(t, stompFixture(t, reply, nil))
		if s != nil || err != errStomp {
			t.Fatal("잘못된 CONNECTED 허용 또는 원본 오류 노출")
		}
	}
	var requests atomic.Int32
	redirect := restFixture(t, func(w http.ResponseWriter, r *http.Request) {
		requests.Add(1)
		http.Redirect(w, r, "/private", http.StatusFound)
	})
	if _, err := fixtureSocket(t, redirect); err != errSocket || requests.Load() != 1 {
		t.Fatal("리다이렉트 허용 또는 오류 노출")
	}
	for _, origin := range []string{"http://localhost:443", "https://localhost:65536", "https://localhost:58443@localhost:58443", "https://localhost:58443/other"} {
		if _, err := openSocket(t.Context(), origin, 8, "test.jwt.value", "mock_csrf"); err != errSocket {
			t.Fatal("허용하지 않은 대상")
		}
	}
	for _, bad := range [][2]string{{"a.b.c; bogus=x", "csrf"}, {"a.b.c", "csrf\nfoo"}} {
		roots := redirect.client.Transport.(*http.Transport).TLSClientConfig.RootCAs
		if _, err := dialSTOMP(t.Context(), redirect.origin, 8, bad[0], bad[1], roots); err != errSocket || requests.Load() != 1 {
			t.Fatal("인증 입력 오류 미차단")
		}
	}
}

func TestSTOMPExpiryAndTimeout(t *testing.T) {
	for _, expired := range []bool{false, true} {
		a := stompFixture(t, testConnected, func(ws *websocket.Conn) {
			if expired {
				ws.WriteControl(websocket.CloseMessage, websocket.FormatCloseMessage(4401, "private"), time.Now().Add(time.Second))
			}
			ws.ReadMessage()
		})
		s, err := fixtureSocket(t, a)
		if err != nil {
			t.Fatal(err)
		}
		want := errSocket
		if expired {
			want = errSocketExpired
		} else {
			s.stream.timeout = 20 * time.Millisecond
		}
		if err := s.read(t.Context(), func(string, []byte) error { return nil }); err != want {
			t.Fatal("예상하지 않은 종료 또는 수신 대기")
		}
	}
}

func TestSTOMPBoundaries(t *testing.T) {
	for _, input := range []string{
		"MESSAGE\nsubscription:room\nsubscription:ack\n\n\x00",
		"CONNECTED\nversion:1.1\nversion:1.2\n\n\x00",
		"MESSAGE\ncontent-length:1\n\nab\x00", "MESSAGE\ncontent-length:-1\n\n", "MESSAGE\ncontent-length:1048577\n\n", "MESSAGE\nmalformed\n\n\x00", "MESSAGE\n\n" + strings.Repeat("x", stompLimit+1) + "\x00"} {
		if _, err := readSTOMP(bufio.NewReader(strings.NewReader(input))); err == nil {
			t.Fatal("잘못된 프레임 허용")
		}
	}
	body := strings.Repeat("가", 5000)
	for _, header := range []string{"", fmt.Sprintf("content-length:%d\n", len(body))} {
		input := "MESSAGE\nsubscription:room\n" + header + "\n" + body + "\x00"
		got, err := readSTOMP(bufio.NewReader(strings.NewReader(input)))
		if err != nil || string(got.body) != body {
			t.Fatal("큰 배치 수신 오류")
		}
	}
}
