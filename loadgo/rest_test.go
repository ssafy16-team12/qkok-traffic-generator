package main

import (
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/tls"
	"crypto/x509"
	"fmt"
	"math/big"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

// 테스트에만 사용하는 localhost 인증서로 실제 TLS 검증을 거친다.
func restFixture(t *testing.T, handler http.HandlerFunc) *api {
	t.Helper()
	pub, key, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	cert := x509.Certificate{
		SerialNumber: big.NewInt(1), DNSNames: []string{"localhost"},
		NotBefore: time.Now().Add(-time.Minute), NotAfter: time.Now().Add(time.Hour),
	}
	der, err := x509.CreateCertificate(rand.Reader, &cert, &cert, pub, key)
	if err != nil {
		t.Fatal(err)
	}
	s := httptest.NewUnstartedServer(handler)
	s.TLS = &tls.Config{Certificates: []tls.Certificate{{Certificate: [][]byte{der}, PrivateKey: key}}}
	s.EnableHTTP2 = true
	s.StartTLS()
	t.Cleanup(s.Close)
	a, err := newAPI(&plan{Origin: strings.Replace(s.URL, "127.0.0.1", "localhost", 1)})
	if err != nil {
		t.Fatal(err)
	}
	transport := a.client.Transport.(*http.Transport)
	if transport.Proxy != nil || a.client.Jar != nil || transport.TLSClientConfig != nil {
		t.Fatal("공유 프록시·쿠키 저장소 또는 TLS 재정의")
	}
	pool := x509.NewCertPool()
	pool.AddCert(s.Certificate())
	a.roots = pool
	transport.TLSClientConfig = &tls.Config{RootCAs: pool}
	t.Cleanup(a.close)
	return a
}

const (
	restVisitBody = `{"id":8,"myRole":"PARTICIPANT","status":"LIVE"}`
	restFlags     = "; Secure; HttpOnly; Path=/; SameSite=Lax"
)

func TestRESTParticipantIsolation(t *testing.T) {
	var joins, visits atomic.Int32
	a := restFixture(t, func(w http.ResponseWriter, r *http.Request) {
		cookie, err := r.Cookie("__Host-qkok-access")
		if err != nil || len(r.CookiesNamed("__Host-qkok-access")) != 1 {
			t.Error("로그인 쿠키 오류")
			return
		}
		id := strings.Split(cookie.Value, ".")[1]
		csrf := "csrf_" + id
		w.Header().Set("Content-Type", "application/json;charset=UTF-8")
		// 같은 연결을 공유해도 다른 요청의 쿠키를 저장하거나 전송하지 않는다.
		w.Header().Add("Set-Cookie", "another=unrelated"+restFlags)
		if len(r.CookiesNamed("another")) != 0 {
			t.Error("불필요한 쿠키 전송")
		}
		switch r.Method + " " + r.URL.Path {
		case "GET /api/me":
			fmt.Fprintf(w, `{"id":%s}`, id)
		case "GET /api/events/by-code/QKOK":
			fmt.Fprint(w, `{"id":8,"status":"LIVE"}`)
		case "GET /api/csrf":
			w.Header().Add("Set-Cookie", "__Host-qkok-csrf="+csrf+restFlags)
			fmt.Fprintf(w, `{"headerName":"X-XSRF-TOKEN","token":"%s"}`, csrf)
		case "POST /api/events/8/join":
			token, err := r.Cookie("__Host-qkok-csrf")
			if err != nil || token.Value != csrf || r.Header.Get("X-XSRF-TOKEN") != csrf {
				t.Error("사용자별 CSRF 정보 불일치")
			}
			joins.Add(1)
			fmt.Fprint(w, restVisitBody)
		case "GET /api/events/8":
			visits.Add(1)
			fmt.Fprint(w, restVisitBody)
		default:
			t.Error("예상 밖의 요청")
		}
	})
	const count = 20
	var group sync.WaitGroup
	for id := int64(1); id <= count; id++ {
		group.Go(func() {
			token := fmt.Sprintf("test.%d.token", id)
			value, err := a.enter(t.Context(), id, token, "QKOK", 8)
			if err != nil || value != fmt.Sprintf("csrf_%d", id) {
				t.Error("동시 입장 검증 실패")
			}
			if a.verify(t.Context(), token, 8) != nil {
				t.Error("재확인 실패")
			}
		})
	}
	group.Wait()
	if joins.Load() != count || visits.Load() != 2*count {
		t.Fatal("입장·재확인 횟수 오류")
	}
}

func TestRESTRejectsUnsafeInputs(t *testing.T) {
	for _, origin := range []string{
		"http://localhost:58443", "https://127.0.0.1:58443", "https://localhost:0",
		"https://localhost:65536", "https://localhost:00001", "https://localhost:1/",
		"https://localhost:443@elsewhere", "https://localhost:123?a=1",
	} {
		if _, err := newAPI(&plan{Origin: origin}); err == nil {
			t.Error("출처 오류 무시")
		}
	}
	a := restFixture(t, func(http.ResponseWriter, *http.Request) { t.Error("입력 오류 후 요청 전송") })
	for _, args := range [][2]string{{"a.b.c", "../x"}, {"a.b.c;other=1", "QKOK"}} {
		if _, err := a.enter(t.Context(), 1, args[0], args[1], 8); err == nil {
			t.Error("잘못된 입력 허용")
		}
	}
	ctx, cancel := context.WithCancel(t.Context())
	cancel()
	if err := a.verify(ctx, "a.b.c", 8); err == nil {
		t.Fatal("취소된 요청 통과")
	}
}

func TestRESTRejectsCookieAndVisitErrors(t *testing.T) {
	const csrfBody = `{"headerName":"X-XSRF-TOKEN","token":"private"}`
	const cookie = "__Host-qkok-csrf=private"
	tests := []struct {
		name   string
		step   int32
		body   string
		cookie string
	}{
		{"본인 불일치", 1, `{"id":2}`, ""},
		{"종료 행사", 2, `{"id":8,"status":"ENDED"}`, ""},
		{"다른 행사", 2, `{"id":9,"status":"LIVE"}`, ""},
		{"리다이렉트", 2, "", ""},
		{"헤더 불일치", 3, `{"headerName":"Other","token":"private"}`, cookie + restFlags},
		{"쿠키 누락", 3, csrfBody, ""},
		{"쿠키 불일치", 3, csrfBody, "__Host-qkok-csrf=wrong" + restFlags},
		{"Secure 누락", 3, csrfBody, cookie + "; HttpOnly; SameSite=Lax; Path=/"},
		{"HttpOnly 누락", 3, csrfBody, cookie + "; Secure; SameSite=Lax; Path=/"},
		{"다른 도메인", 3, csrfBody, cookie + restFlags + "; Domain=localhost"},
		{"만료 쿠키", 3, csrfBody, cookie + restFlags + "; Max-Age=0"},
		{"참여자 아님", 4, `{"id":8,"myRole":"HOST","status":"LIVE"}`, ""},
		{"입장 후 종료", 5, `{"id":8,"myRole":"PARTICIPANT","status":"ENDED"}`, ""},
		{"응답 형식 오류", 5, restVisitBody + "private", ""},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			var step atomic.Int32
			a := restFixture(t, func(w http.ResponseWriter, r *http.Request) {
				n := step.Add(1)
				w.Header().Set("Content-Type", "application/json")
				if n == tc.step {
					if tc.body == "" {
						http.Redirect(w, r, "/private", 302)
						return
					}
					if tc.cookie != "" {
						w.Header().Add("Set-Cookie", tc.cookie)
					}
					fmt.Fprint(w, tc.body)
					return
				}
				switch n {
				case 1:
					fmt.Fprint(w, `{"id":1}`)
				case 3:
					w.Header().Add("Set-Cookie", cookie+restFlags)
					fmt.Fprint(w, csrfBody)
				default:
					fmt.Fprint(w, restVisitBody)
				}
			})
			csrf, err := a.enter(t.Context(), 1, "a.private.c", "private", 8)
			if err == nil || csrf != "" || strings.Contains(err.Error(), "private") || step.Load() != tc.step {
				t.Error("오류 시 다음 요청 진행 또는 민감값 노출")
			}
		})
	}
}
