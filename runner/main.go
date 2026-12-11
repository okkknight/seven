// Visible device runner for a trusted test environment.
package main

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"time"
)

type Config struct {
	BaseURL       string `json:"base_url"`
	EnrollToken   string `json:"enroll_token,omitempty"`
	RegisteredURL string `json:"registered_url,omitempty"`
	Registration
}
type Registration struct {
	ID    string `json:"device_id,omitempty"`
	Token string `json:"device_token,omitempty"`
}
type Job struct {
	ID     string `json:"job_id"`
	Action string `json:"action"`
	Script string `json:"script,omitempty"`
}
type Result struct {
	ID     string `json:"job_id"`
	Status string `json:"status"`
	Output string `json:"output"`
}
type limited struct {
	mu sync.Mutex
	b  bytes.Buffer
}

func (l *limited) Write(p []byte) (int, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	n := len(p)
	remaining := 32768 - l.b.Len()
	if remaining > 0 {
		if remaining < n {
			l.b.Write(p[:remaining])
		} else {
			l.b.Write(p)
		}
	}
	return n, nil
}
func (l *limited) String() string {
	l.mu.Lock()
	defer l.mu.Unlock()
	return strings.ToValidUTF8(l.b.String(), "�")
}

var httpc = &http.Client{Timeout: 25 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}

func call(ctx context.Context, method, endpoint, token string, in, out any) (int, error) {
	var body io.Reader
	if in != nil {
		b, e := json.Marshal(in)
		if e != nil {
			return 0, e
		}
		body = bytes.NewReader(b)
	}
	req, e := http.NewRequestWithContext(ctx, method, endpoint, body)
	if e != nil {
		return 0, e
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+token)
	resp, e := httpc.Do(req)
	if e != nil {
		return 0, e
	}
	defer resp.Body.Close()
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return resp.StatusCode, fmt.Errorf("HTTP %d", resp.StatusCode)
	}
	if out != nil && resp.StatusCode != 204 {
		e = json.NewDecoder(io.LimitReader(resp.Body, 1<<20)).Decode(out)
	}
	return resp.StatusCode, e
}
func command(action string) (string, []string, bool) {
	if runtime.GOOS == "windows" {
		switch action {
		case "hostname":
			return "hostname.exe", nil, true
		case "system":
			return "cmd.exe", []string{"/c", "ver"}, true
		case "time":
			return "powershell.exe", []string{"-NoProfile", "-NonInteractive", "-Command", "Get-Date -Format o"}, true
		case "disk":
			return "powershell.exe", []string{"-NoProfile", "-NonInteractive", "-Command", "Get-PSDrive -PSProvider FileSystem | Select-Object Name,Used,Free"}, true
		}
	}
	switch action {
	case "hostname":
		return "hostname", nil, true
	case "system":
		return "uname", []string{"-srm"}, true
	case "time":
		return "date", []string{"-u"}, true
	case "disk":
		return "df", []string{"-h"}, true
	}
	return "", nil, false
}
func emitUI(kind, value string) {
	if os.Getenv("PERSONALAGENT_GUI") == "1" {
		event, _ := json.Marshal(map[string]string{"type": kind, "value": value})
		fmt.Printf("RUNNER_UI %s\n", event)
	}
}

func execute(ctx context.Context, j Job, input <-chan string, confirmDiagnostics, autoApprove bool, workspace codeWorkspace, onStart func() error) Result {
	r := Result{ID: j.ID, Status: "denied", Output: "Declined or unsupported action"}
	if j.Action == codeAction {
		if workspace.mode == "" || !validScript(j.Script) {
			return Result{ID: j.ID, Status: "error", Output: "Code workspace unavailable or script invalid"}
		}
		if workspace.mode == fullMode && !autoApprove && !workspace.confirm(ctx, j.Script, input) {
			return Result{ID: j.ID, Status: "denied", Output: "Script was not approved on the Runner"}
		}
		if ctx.Err() != nil || onStart() != nil {
			return Result{ID: j.ID, Status: "error", Output: "Could not start code job"}
		}
		fmt.Println("Running code:", workspace.mode)
		emitUI("running", j.Action)
		return workspace.run(ctx, j)
	}
	name, args, ok := command(j.Action)
	if !ok {
		return r
	}
	if confirmDiagnostics {
		if os.Getenv("PERSONALAGENT_GUI") == "1" {
			emitUI("confirm", j.Action)
		} else {
			fmt.Printf("\nRemote request: %s\nRun %s %q on this device? [y/N] ", j.Action, name, args)
		}
		var line string
		select {
		case <-ctx.Done():
			emitUI("confirmation_end", "")
			return r
		case line = <-input:
		}
		emitUI("confirmation_end", "")
		if !strings.EqualFold(strings.TrimSpace(line), "y") {
			return r
		}
	}
	if ctx.Err() != nil {
		return r
	}
	if err := onStart(); err != nil {
		return Result{ID: j.ID, Status: "error", Output: "Could not send start status"}
	}
	fmt.Println("Running device diagnostic:", j.Action)
	emitUI("running", j.Action)
	c, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	cmd := exec.CommandContext(c, name, args...)
	b := &limited{}
	cmd.Stdout = b
	cmd.Stderr = b
	cmd.WaitDelay = 2 * time.Second
	e := cmd.Run()
	r.Status = "ok"
	r.Output = b.String()
	if e != nil {
		r.Status = "error"
		r.Output += "\n" + e.Error()
	}
	return r
}
func main() {
	exe, e := os.Executable()
	if e != nil {
		fmt.Println(e)
		return
	}
	path := filepath.Join(filepath.Dir(exe), "runner.json")
	fullAccess := flag.Bool("full-access", false, "review each code job before running with current user access")
	autoApprove := flag.Bool("auto-approve-full", false, "run full-access scripts without per-script confirmation")
	flag.Parse()
	if flag.NArg() > 1 {
		flag.Usage()
		return
	}
	if flag.NArg() == 1 {
		path = flag.Arg(0)
	}
	raw, e := os.ReadFile(path)
	if e != nil {
		fmt.Println("Read runner.json:", e)
		return
	}
	var cfg Config
	if json.Unmarshal(raw, &cfg) != nil {
		fmt.Println("Invalid configuration")
		return
	}
	cfg.BaseURL = strings.TrimRight(cfg.BaseURL, "/")
	u, e := url.Parse(cfg.BaseURL)
	if e != nil || u.Host == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" || (u.Scheme != "https" && !(u.Scheme == "http" && (u.Hostname() == "127.0.0.1" || u.Hostname() == "localhost" || u.Hostname() == "::1"))) {
		fmt.Println("Use HTTPS or HTTP on loopback.")
		return
	}
	fmt.Printf("Personal Agent Runner\nServer: %s\nCtrl+C to disconnect.\n", cfg.BaseURL)
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt)
	defer stop()
	name, _ := os.Hostname()
	mode := workspaceMode
	if *fullAccess {
		mode = fullMode
	}
	workspace, err := openCodeWorkspace(mode)
	if err != nil {
		fmt.Println("Code execution unavailable:", err)
		emitUI("code_unavailable", "当前设备的代码执行环境不可用。")
		workspace = codeWorkspace{}
	} else {
		fmt.Printf("Code mode: %s in %s\n", workspace.mode, workspace.dir)
	}
	var input chan string
	if e := ensureRegistration(ctx, path, &cfg, name); e != nil {
		fmt.Println(e)
		return
	}
	confirmDiagnostics := os.Getenv("PERSONALAGENT_CONFIRM_DIAGNOSTICS") == "1"
	if confirmDiagnostics || (workspace.mode == fullMode && !*autoApprove) {
		input = make(chan string)
		go func() {
			defer close(input)
			scanner := bufio.NewScanner(os.Stdin)
			for scanner.Scan() {
				select {
				case input <- scanner.Text():
				default:
					// Nobody is awaiting confirmation. Discard stray input.
				}
			}
		}()
	}
	runWebSocket(ctx, u, cfg.Registration, name, input, confirmDiagnostics, *autoApprove, workspace)
}
