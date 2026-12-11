package main

import (
	"context"
	"crypto/rand"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"time"
	"unicode"
	"unicode/utf8"
)

const (
	codeAction     = "code"
	maxScriptBytes = 16 * 1024
	workspaceMode  = "workspace"
	fullMode       = "full_review"
)

type codeWorkspace struct {
	mode string
	dir  string
}

func openCodeWorkspace(mode string) (codeWorkspace, error) {
	if runtime.GOOS != "darwin" && runtime.GOOS != "linux" {
		return codeWorkspace{}, fmt.Errorf("native code execution is available on macOS and Linux")
	}
	home, err := os.UserHomeDir()
	if err != nil {
		return codeWorkspace{}, err
	}
	dir := filepath.Join(home, ".seven")
	if err := os.MkdirAll(dir, 0700); err != nil {
		return codeWorkspace{}, err
	}
	return codeWorkspace{mode: mode, dir: dir}, nil
}

func validScript(script string) bool {
	if !utf8.ValidString(script) || strings.TrimSpace(script) == "" || len(script) > maxScriptBytes {
		return false
	}
	return strings.IndexFunc(script, func(r rune) bool {
		return r != '\n' && r != '\t' && !unicode.IsPrint(r)
	}) < 0
}

func (w codeWorkspace) confirm(ctx context.Context, script string, input <-chan string) bool {
	if input == nil {
		return false
	}
	nonce := strings.ToLower(rand.Text())
	defer emitUI("confirmation_end", "")
	if os.Getenv("PERSONALAGENT_GUI") == "1" {
		emitUI("confirm_code", nonce+"\n"+w.dir+"\n"+script)
	} else {
		fmt.Printf("\nFull access request in %q. Review the entire script:\n\n%s\n\nType approve %s to run, or deny %s to decline.\n", w.dir, script, nonce, nonce)
	}
	for {
		select {
		case <-ctx.Done():
			return false
		case response, ok := <-input:
			if !ok || response == "deny "+nonce {
				return false
			}
			if response == "approve "+nonce {
				return ctx.Err() == nil
			}
		}
	}
}

func (w codeWorkspace) command(ctx context.Context, script string) *exec.Cmd {
	cmd := exec.CommandContext(ctx, "/bin/bash", "--posix", "-eu", "-c", script)
	cmd.Dir = w.dir
	cmd.Env = append(os.Environ(), "PWD="+w.dir)
	return cmd
}

func (w codeWorkspace) run(ctx context.Context, job Job) Result {
	result := Result{ID: job.ID, Status: "error"}
	timeout, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	cmd := w.command(timeout, job.Script)
	setExecutionGroup(cmd)
	output := &limited{}
	cmd.Stdout, cmd.Stderr = output, output
	cmd.WaitDelay = time.Second
	err := cmd.Run()
	if cmd.Process != nil {
		stopExecutionGroup(cmd)
	}
	result.Output = output.String()
	if err == nil {
		result.Status = "ok"
	} else {
		result.Output += "\n" + err.Error()
	}
	return result
}
