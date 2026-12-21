package main

import (
	"bufio"
	"context"
	"encoding/json"
	"io"
	"os"
	"os/signal"
	"syscall"
)

// 부모가 최종 표본을 읽고 파이프를 닫을 때까지 대기한다.
// 부모가 도중에 종료되면 EOF로 즉시 부하를 중단한다.
func main() {
	if info, err := os.Stdin.Stat(); err != nil || info.Mode()&os.ModeNamedPipe == 0 {
		os.Exit(2)
	}
	reader := bufio.NewReader(io.LimitReader(os.Stdin, 64<<20))
	line, err := reader.ReadBytes('\n')
	var p plan
	if err != nil || json.Unmarshal(line, &p) != nil {
		os.Exit(2)
	}
	ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer cancel()
	if p.Profile == "film" {
		runFilm(ctx, &p, reader, json.NewEncoder(os.Stdout))
		return
	}
	go func() {
		reader.ReadByte()
		cancel()
	}()
	out := json.NewEncoder(os.Stdout)
	result := execute(ctx, &p, func(counts []int) {
		if out.Encode(counts) != nil {
			cancel()
		}
	})
	if out.Encode(result) != nil {
		os.Exit(2)
	}
	<-ctx.Done()
}
