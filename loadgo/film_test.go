package main

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"strings"
	"testing"
	"time"

	"github.com/gorilla/websocket"
)

func TestFilmControlStopsAtEOFAndRejectsEarlySend(t *testing.T) {
	for _, line := range []string{"", `{"op":"send"}`, "bad"} {
		ctx, cancel := context.WithCancel(t.Context())
		f := &filmPipe{commands: make(chan filmCommand)}
		f.read(ctx, bufio.NewReader(strings.NewReader(line+"\n")), cancel)
		if ctx.Err() == nil {
			t.Fatal("부모 종료 또는 잘못된 요청 뒤에 실행")
		}
	}
	p := fixture()
	p.Profile = "film"
	p.Actions = nil
	var result bytes.Buffer
	runFilm(t.Context(), &p, bufio.NewReader(strings.NewReader("")), json.NewEncoder(&result))
	if !strings.Contains(result.String(), `"status":"plan"`) || strings.Contains(result.String(), "a.b.") {
		t.Fatal("촬영 주소 제한 또는 토큰 보호 오류")
	}
}

func TestFilmSendWindow(t *testing.T) {
	a := stompFixture(t, testConnected, func(ws *websocket.Conn) {
		_, frame, err := ws.ReadMessage()
		if err != nil || !strings.HasPrefix(string(frame), "SEND\n") || !strings.Contains(string(frame), metricsPrivate) {
			t.Error("전송 누락")
		}
		_, frame, _ = ws.ReadMessage()
		if strings.HasPrefix(string(frame), "SEND\n") {
			t.Error("중복 전송")
		}
	})
	c, err := fixtureSocket(t, a)
	if err != nil {
		t.Fatal(err)
	}
	defer c.close()
	var out bytes.Buffer
	f := filmPipe{out: json.NewEncoder(&out)}
	s := stage{plan: &plan{People: []person{{User: 11}}}, stats: newMetrics(7, 1), sockets: []*socket{c}}
	s.stats.start(11, time.Now())
	metricFeed(t, s.stats, 11, "ack", metricsJoin, time.Now(), true)
	cmd := filmCommand{Op: "send", Actions: []action{{1, metricsPrivate}}, Burst: true}
	if cmd.valid(2501) || !cmd.valid(2500) {
		t.Fatal("선착순 인원 제한")
	}
	for _, state := range []string{"expired", "paused", "active"} {
		f.paused.Store(state == "paused")
		if state != "expired" {
			cmd.Deadline = time.Now().Add(250 * time.Millisecond).UnixNano()
		}
		if result := f.send(t.Context(), &s, cmd); result != "" {
			t.Fatal(result)
		}
	}
	if strings.Count(out.String(), `"count":0`) != 2 || strings.Count(out.String(), `"count":1`) != 1 || strings.Contains(out.String(), metricsPrivate) {
		t.Fatal("발화 창·출력 오류")
	}
}
