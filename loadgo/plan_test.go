package main

import (
	"fmt"
	"testing"
	"time"
)

func fixture() plan {
	p := plan{Origin: "https://localhost:443", JoinCode: "ABC", Event: 1, Expiry: time.Now().Unix() + 900, Rate: 100, Profile: "normal", Actions: []action{{1, "안녕하세요"}}}
	for i := 1; i <= 100; i++ {
		p.People = append(p.People, person{int64(i), fmt.Sprintf("a.b.%d", i)})
	}
	return p
}

func TestValidate(t *testing.T) {
	p := fixture()
	if p.validate() != nil {
		t.Fatal("기본 계획 오류")
	}
	for i, change := range []func(*plan){
		func(p *plan) { p.Rate = 101 }, func(p *plan) { p.Expiry = time.Now().Unix() + 30 },
		func(p *plan) { p.People[0].Token = p.People[1].Token }, func(p *plan) { p.People[0].User = 2 },
		func(p *plan) { p.Profile = "first-come" }, func(p *plan) { p.Actions[0].Participant = 101 },
		func(p *plan) { p.Actions[0].Text = "a\nb" }, func(p *plan) { p.People = p.People[:99] },
		func(p *plan) {
			p.Profile = "first-come"
			for len(p.Actions) < 50 {
				p.Actions = append(p.Actions, p.Actions[0])
			}
		},
	} {
		p := fixture()
		change(&p)
		if p.validate() == nil {
			t.Errorf("잘못된 입력 허용 %d", i)
		}
	}
}

func TestSlots(t *testing.T) {
	p := fixture()
	p.Actions = make([]action, 100)
	if start, end := p.slot(99); start != 59400*time.Millisecond || end != time.Minute {
		t.Fatal(start, end)
	}
	p.Profile = "first-come"
	p.Actions = make([]action, 5000)
	for i := range p.Actions {
		start, end := p.slot(i)
		if start != time.Duration(i*12/5000)*250*time.Millisecond || end-start != 250*time.Millisecond || end > 3*time.Second {
			t.Fatal(i)
		}
	}
}
