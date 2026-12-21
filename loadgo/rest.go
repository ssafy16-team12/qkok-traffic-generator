package main

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"mime"
	"net"
	"net/http"
	"regexp"
	"strconv"
	"time"
)

const (
	restLoginCookie = "__Host-qkok-access"
	restCSRFCookie  = "__Host-qkok-csrf"
	restCSRFHeader  = "X-XSRF-TOKEN"
)

var (
	restOrigin = regexp.MustCompile(`^https://localhost:([1-9][0-9]{0,4})$`)
	restCSRF   = regexp.MustCompile(`^[a-zA-Z0-9_-]{1,256}$`)
)

// 연결 풀만 공유한다. 쿠키 저장소를 두지 않고 요청마다 해당 참여자의 값만 넣는다.
type api struct {
	origin string
	client *http.Client
}

func newAPI(origin string) (*api, error) {
	parts := restOrigin.FindStringSubmatch(origin)
	if parts == nil {
		return nil, errors.New("로컬 HTTPS 출처를 확인하세요")
	}
	if _, err := strconv.ParseUint(parts[1], 10, 16); err != nil {
		return nil, errors.New("로컬 포트 범위를 확인하세요")
	}
	dialer := net.Dialer{Timeout: 5 * time.Second}
	transport := &http.Transport{
		// DNS와 시스템 프록시를 거치지 않는다. TLS 검증 대상은 여전히 localhost다.
		DialContext: func(ctx context.Context, network, addr string) (net.Conn, error) {
			if addr != "localhost:"+parts[1] {
				return nil, errors.New("허용되지 않은 연결 대상")
			}
			return dialer.DialContext(ctx, "tcp4", "127.0.0.1:"+parts[1])
		},
		ForceAttemptHTTP2:   true,
		MaxConnsPerHost:     32,
		MaxIdleConnsPerHost: 32,
		IdleConnTimeout:     30 * time.Second,
		TLSHandshakeTimeout: 5 * time.Second,
	}
	return &api{origin: origin, client: &http.Client{
		Transport: transport, Timeout: 10 * time.Second,
		CheckRedirect: func(*http.Request, []*http.Request) error {
			return http.ErrUseLastResponse
		},
	}}, nil
}

func (a *api) close() {
	a.client.CloseIdleConnections()
}

type apiReply struct {
	ID         int64  `json:"id"`
	Status     string `json:"status"`
	Role       string `json:"myRole"`
	HeaderName string `json:"headerName"`
	Token      string `json:"token"`
}

func (r apiReply) participant(event int64) bool {
	return r.ID == event && r.Status == "LIVE" && r.Role == "PARTICIPANT"
}

func validCSRFCookie(resp *http.Response, value string) bool {
	found := false
	for _, cookie := range resp.Cookies() {
		if cookie.Name != restCSRFCookie {
			continue
		}
		if found || cookie.Value != value || cookie.Domain != "" || cookie.Path != "/" ||
			!cookie.Secure || !cookie.HttpOnly || cookie.SameSite != http.SameSiteLaxMode ||
			cookie.MaxAge < 0 || (!cookie.Expires.IsZero() && !time.Now().Before(cookie.Expires)) {
			return false
		}
		found = true
	}
	return found
}

// 원본 오류에는 URL의 참여 코드, 서버 응답 등이 들어갈 수 있어 호출부에서 단계만 보고한다.
func (a *api) request(ctx context.Context, method, path, token, csrf string) (apiReply, bool) {
	req, err := http.NewRequestWithContext(ctx, method, a.origin+path, nil)
	if err != nil {
		return apiReply{}, false
	}
	req.AddCookie(&http.Cookie{Name: restLoginCookie, Value: token})
	if csrf != "" {
		req.AddCookie(&http.Cookie{Name: restCSRFCookie, Value: csrf})
		if method == http.MethodPost {
			req.Header.Set(restCSRFHeader, csrf)
		}
	}
	resp, err := a.client.Do(req)
	if err != nil {
		return apiReply{}, false
	}
	defer resp.Body.Close()
	kind, _, err := mime.ParseMediaType(resp.Header.Get("Content-Type"))
	if resp.StatusCode != http.StatusOK || err != nil || kind != "application/json" {
		return apiReply{}, false
	}
	const limit = 1 << 20
	raw, err := io.ReadAll(io.LimitReader(resp.Body, limit+1))
	var reply apiReply
	if err != nil || len(raw) > limit || json.Unmarshal(raw, &reply) != nil {
		return apiReply{}, false
	}
	if path == "/api/csrf" && (reply.HeaderName != restCSRFHeader ||
		!restCSRF.MatchString(reply.Token) || !validCSRFCookie(resp, reply.Token)) {
		return apiReply{}, false
	}
	return reply, true
}

func (a *api) enter(ctx context.Context, user int64, token, joinCode string, event int64) (string, error) {
	if user <= 0 || event <= 0 || !tokenPattern.MatchString(token) || !codePattern.MatchString(joinCode) {
		return "", errors.New("발급 정보와 참여 코드 형식을 확인하세요")
	}
	me, ok := a.request(ctx, http.MethodGet, "/api/me", token, "")
	if !ok || me.ID != user {
		return "", errors.New("참여자 본인 확인 실패")
	}
	room, ok := a.request(ctx, http.MethodGet, "/api/events/by-code/"+joinCode, token, "")
	if !ok || room.ID != event || room.Status != "LIVE" {
		return "", errors.New("대상 LIVE 행사 확인 실패")
	}
	csrf, ok := a.request(ctx, http.MethodGet, "/api/csrf", token, "")
	if !ok {
		return "", errors.New("참여자 CSRF 발급 확인 실패")
	}
	path := "/api/events/" + strconv.FormatInt(event, 10)
	joined, ok := a.request(ctx, http.MethodPost, path+"/join", token, csrf.Token)
	if !ok || !joined.participant(event) {
		return "", errors.New("행사 입장 실패")
	}
	if err := a.verify(ctx, token, event); err != nil {
		return "", err
	}
	return csrf.Token, nil
}

func (a *api) verify(ctx context.Context, token string, event int64) error {
	if event <= 0 || !tokenPattern.MatchString(token) {
		return errors.New("행사 재확인 정보 오류")
	}
	visit, ok := a.request(ctx, http.MethodGet, "/api/events/"+strconv.FormatInt(event, 10), token, "")
	if !ok || !visit.participant(event) {
		return errors.New("행사 LIVE 상태와 참여자 역할 확인 실패")
	}
	return nil
}
