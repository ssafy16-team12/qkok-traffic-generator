package main

import (
	"crypto/ed25519"
	"crypto/rand"
	"crypto/x509"
	"encoding/pem"
	"math/big"
	"net/http"
	"testing"
	"time"
)

func lanCertificate(t *testing.T, host string, ca bool) string {
	t.Helper()
	pub, key, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	cert := x509.Certificate{
		SerialNumber: big.NewInt(2), DNSNames: []string{host},
		BasicConstraintsValid: true, IsCA: ca,
		NotBefore: time.Now().Add(-time.Minute), NotAfter: time.Now().Add(time.Hour),
	}
	der, err := x509.CreateCertificate(rand.Reader, &cert, &cert, pub, key)
	if err != nil {
		t.Fatal(err)
	}
	return string(pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der}))
}

func TestLANEndpoint(t *testing.T) {
	cert := lanCertificate(t, lanHost, false)
	p := plan{Mode: "lan", Origin: lanOrigin, ServerIP: "192.168.50.10", Certificate: cert}
	a, err := newAPI(&p)
	if err != nil {
		t.Fatal(err)
	}
	defer a.close()
	tr := a.client.Transport.(*http.Transport)
	if tr.Proxy != nil || tr.TLSClientConfig.RootCAs != a.roots || a.roots == nil || tr.TLSClientConfig.InsecureSkipVerify || a.address != "192.168.50.10:58443" || a.authority != "qkok-load.test:58443" || tr.TLSClientConfig.ServerName != lanHost {
		t.Fatal("HTTPS와 WSS의 목적지 또는 TLS 제한 누락")
	}
	if _, err := a.dial(t.Context(), "tcp", "localhost:58443"); err == nil {
		t.Fatal("다른 목적지 허용")
	}
	for _, ip := range []string{"", "127.0.0.1", "localhost", "8.8.8.8", "::ffff:192.168.50.10", "169.254.169.254", "172.32.0.1", "100.64.0.1", "192.168.50.010", "0.0.0.0"} {
		invalid := p
		invalid.ServerIP = ip
		if _, err := invalid.target(); err == nil {
			t.Error("사설 IPv4 이외 허용", ip)
		}
	}
	for _, value := range []string{"", cert + cert, "key" + cert, cert + "key", lanCertificate(t, "localhost", false), lanCertificate(t, lanHost, true)} {
		invalid := p
		invalid.Certificate = value
		if _, err := invalid.target(); err == nil {
			t.Error("잘못된 인증서 허용")
		}
	}
	for _, v := range []plan{{Origin: lanOrigin}, {Mode: "local", Origin: lanOrigin}, {Mode: "other", Origin: lanOrigin, ServerIP: p.ServerIP, Certificate: cert}, {Mode: "lan", Origin: "https://localhost:58443", ServerIP: p.ServerIP, Certificate: cert}, {Origin: "https://localhost:58443", ServerIP: p.ServerIP}} {
		if _, err := v.target(); err == nil {
			t.Error("모드와 대상 혼용 허용")
		}
	}
}
