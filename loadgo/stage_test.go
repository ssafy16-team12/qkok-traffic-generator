package main

import (
	"context"
	"net/http"
	"strings"
	"testing"
	"time"

	"github.com/gorilla/websocket"
)

func TestNoTrafficOnCancellationOrInvalidPlan(t *testing.T) {
	p := fixture()
	p.Origin = "https://example.com"
	if execute(t.Context(), &p, nil)["status"] != "invalid_origin" {
		t.Fatal("외부 대상 허용")
	}
	p.Origin = "https://localhost:443"
	ctx, cancel := context.WithCancel(t.Context())
	cancel()
	row := execute(ctx, &p, nil)
	if row["status"] != "interrupted" || row["sent"] != 0 || row["started"] != 0 {
		t.Fatal("중단 후 실행")
	}
	p.Expiry = time.Now().Unix() + 1
	if execute(t.Context(), &p, nil)["status"] != "expiry" {
		t.Fatal("남은 수명 부족")
	}
}

func TestEntryFailureStopsBeforeSocket(t *testing.T) {
	p := fixture()
	a := restFixture(t, func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/api/me" {
			t.Error("인증 실패 후 진행")
		}
		w.WriteHeader(http.StatusUnauthorized)
	})
	s := stage{plan: &p, api: a, stats: newMetrics(1, len(p.People))}
	if s.run(t.Context()) != "entry" || s.stats.report()["sent"] != 0 {
		t.Fatal("입장 실패 미반영")
	}
}

func TestCancellationStopsFollowingActions(t *testing.T) {
	ctx, cancel := context.WithTimeout(t.Context(), 2*time.Second)
	defer cancel()
	a := stompFixture(t, testConnected, func(ws *websocket.Conn) {
		_, frame, err := ws.ReadMessage()
		if err != nil || !strings.HasPrefix(string(frame), "SEND\n") {
			t.Error("첫 발화 누락")
		}
		cancel()
	})
	conn, err := fixtureSocket(t, a)
	if err != nil {
		t.Fatal(err)
	}
	defer conn.close()
	p := fixture()
	p.Actions = append(p.Actions, action{2, "다음"})
	s := stage{plan: &p, stats: newMetrics(8, 100), sockets: []*socket{conn}}
	s.stats.start(1, time.Now())
	ok, err := s.stats.receive(1, "ack", []byte(`{"type":"ROOM_JOINED","roomId":8,"fromSeq":0}`), time.Now())
	if !ok || err != nil {
		t.Fatal("승인 실패")
	}
	if s.play(ctx) != "cancelled" || s.stats.report()["unconfirmed"] != 1 {
		t.Fatal("중단 중 발화 집계 오류")
	}
}
