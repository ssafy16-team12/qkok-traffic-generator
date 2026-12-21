package main

import (
	"context"
	"crypto/x509"
	"encoding/pem"
	"errors"
	"net"
	"net/netip"
	"regexp"
	"strconv"
	"strings"
	"time"
)

const lanHost = "qkok-load.test"
const lanPort = "58443"
const lanOrigin = "https://" + lanHost + ":" + lanPort

var restOrigin = regexp.MustCompile("^https://localhost:([1-9][0-9]{0,4})$")

// HTTPS와 WSS가 같은 주소와 인증서를 사용하도록 단계 시작 시 한 번만 검증한다.
type endpoint struct {
	origin, host, authority, address string
	roots                            *x509.CertPool
}

func (p *plan) target() (endpoint, error) {
	bad := errors.New("허용되지 않은 부하 시험 대상")
	if p.Mode == "local" || p.Mode == "" {
		parts := restOrigin.FindStringSubmatch(p.Origin)
		if parts == nil || p.ServerIP != "" || p.Certificate != "" {
			return endpoint{}, bad
		}
		if _, err := strconv.ParseUint(parts[1], 10, 16); err != nil {
			return endpoint{}, bad
		}
		return endpoint{origin: p.Origin, host: "localhost", authority: "localhost:" + parts[1], address: "127.0.0.1:" + parts[1]}, nil
	}
	ip, err := netip.ParseAddr(p.ServerIP)
	if p.Mode != "lan" || p.Origin != lanOrigin || err != nil || !ip.Is4() || !ip.IsPrivate() || ip.String() != p.ServerIP {
		return endpoint{}, bad
	}
	raw := strings.TrimSpace(p.Certificate)
	if len(raw) > 65536 || !strings.HasPrefix(raw, "-----BEGIN CERTIFICATE-----\n") || strings.Count(raw, "-----BEGIN") != 1 {
		return endpoint{}, bad
	}
	block, rest := pem.Decode([]byte(raw))
	if block == nil || block.Type != "CERTIFICATE" || len(rest) != 0 || len(block.Headers) != 0 {
		return endpoint{}, bad
	}
	cert, err := x509.ParseCertificate(block.Bytes)
	if err != nil || cert.IsCA || cert.VerifyHostname(lanHost) != nil {
		return endpoint{}, bad
	}
	roots := x509.NewCertPool()
	roots.AddCert(cert)
	return endpoint{origin: lanOrigin, host: lanHost, authority: lanHost + ":" + lanPort, address: p.ServerIP + ":" + lanPort, roots: roots}, nil
}

// DNS와 환경 프록시를 사용하지 않는다. TLS와 STOMP에는 원래 호스트 이름을 유지한다.
func (e endpoint) dial(ctx context.Context, _, addr string) (net.Conn, error) {
	if addr != e.authority || e.address == "" {
		return nil, errors.New("허용되지 않은 연결 대상")
	}
	return (&net.Dialer{Timeout: 5 * time.Second}).DialContext(ctx, "tcp4", e.address)
}
