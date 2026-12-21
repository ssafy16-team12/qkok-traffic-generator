package main

import (
	"crypto/rand"
	"errors"
	"fmt"
	"math"
	"regexp"
	"strings"
	"time"
	"unicode"
	"unicode/utf8"
)

// 쿠키와 발화 계획은 부모 프로세스의 익명 파이프로만 받는다.
type person struct {
	User  int64
	Token string
}

type action struct {
	Participant int
	Text        string
}

type plan struct {
	Mode, ServerIP, Certificate string
	Origin, JoinCode, Profile   string
	Event, Expiry               int64
	Rate                        float64
	People                      []person
	Actions                     []action
}

var (
	codePattern  = regexp.MustCompile("^[A-Za-z0-9]{1,20}$")
	tokenPattern = regexp.MustCompile(`^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$`)
	errPlan      = errors.New("plan")
)

func (p *plan) validate() error {
	n := len(p.People)
	if n < 100 || n%100 != 0 ||
		!(p.Profile == "normal" && len(p.Actions) == n/100 || p.Profile == "first-come" && len(p.Actions) == n/2) {
		return errPlan
	}
	if err := p.validatePeople(); err != nil {
		return err
	}
	used := make(map[int]bool)
	for _, a := range p.Actions {
		if a.Participant < 1 || a.Participant > n || used[a.Participant] ||
			strings.TrimSpace(a.Text) == "" || utf8.RuneCountInString(a.Text) > 500 ||
			strings.IndexFunc(a.Text, func(r rune) bool { return !unicode.IsPrint(r) }) >= 0 {
			return errPlan
		}
		used[a.Participant] = true
	}
	if time.Until(time.Unix(p.Expiry, 0)) <= time.Duration(n-1)*p.interval()+p.duration()+drain {
		return errors.New("expiry")
	}
	return nil
}

const drain = 3 * time.Second

func (p *plan) interval() time.Duration {
	return time.Duration(math.Ceil(float64(time.Second) / p.Rate))
}

func (p *plan) duration() time.Duration {
	if p.Profile == "normal" {
		return time.Minute
	}
	return 3 * time.Second
}

// Python scale.build와 같은 순서와 시각이다. 지연된 구간은 다음 구간으로 이월하지 않는다.
func (p *plan) slot(i int) (time.Duration, time.Duration) {
	count := time.Duration(len(p.Actions))
	if p.Profile == "first-come" {
		const bucket = 250 * time.Millisecond
		start := time.Duration(i) * 12 / count * bucket
		return start, start + bucket
	}
	return p.duration() * time.Duration(i) / count, p.duration() * time.Duration(i+1) / count
}

func messageID() string {
	var b [16]byte
	rand.Read(b[:])
	b[6] = b[6]&0x0f | 0x40
	b[8] = b[8]&0x3f | 0x80
	return fmt.Sprintf("%x-%x-%x-%x-%x", b[:4], b[4:6], b[6:8], b[8:10], b[10:])
}

func (p *plan) validatePeople() error {
	n := len(p.People)
	if n < 1 || n > 10000 || p.Event <= 0 || !codePattern.MatchString(p.JoinCode) || !(p.Rate >= 0.1 && p.Rate <= 100) {
		return errPlan
	}
	users := make(map[int64]bool, n)
	tokens := make(map[string]bool, n)
	for _, v := range p.People {
		if v.User < 1 || users[v.User] || tokens[v.Token] || !tokenPattern.MatchString(v.Token) {
			return errPlan
		}
		users[v.User], tokens[v.Token] = true, true
	}
	return nil
}
