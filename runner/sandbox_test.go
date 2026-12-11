package main

import (
	"context"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"
)

func TestWorkspacePersistsBetweenJobs(t *testing.T) {
	if runtime.GOOS != "darwin" {
		t.Skip("requires the macOS workspace backend")
	}
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("RUNNER_TEST_SECRET", "private")
	workspace, err := openCodeWorkspace(workspaceMode)
	if err != nil {
		t.Fatal(err)
	}

	run := func(script string) Result {
		return workspace.run(context.Background(), Job{ID: "test", Script: script})
	}
	result := run("printf 'hello\\n' > test.txt")
	if result.Status != "ok" {
		t.Fatalf("write workspace: %+v", result)
	}
	if result = run("cat test.txt"); result.Status != "ok" || strings.TrimSpace(result.Output) != "hello" {
		t.Fatalf("file missing in next job: %+v", result)
	}
	if _, err := exec.LookPath("node"); err == nil {
		if result = run("node -e 'console.log(21 * 2)'"); result.Status != "ok" || strings.TrimSpace(result.Output) != "42" {
			t.Fatalf("installed Node unavailable in workspace: %+v", result)
		}
	}
}

func TestFullAccessRequiresThisJobsApproval(t *testing.T) {
	if runtime.GOOS != "darwin" && runtime.GOOS != "linux" {
		t.Skip("requires Unix")
	}
	home := t.TempDir()
	t.Setenv("HOME", home)
	file := filepath.Join(home, "outside")
	executor, err := openCodeWorkspace(fullMode)
	if err != nil {
		t.Fatal(err)
	}
	job := Job{ID: "full", Action: codeAction, Script: fmt.Sprintf("printf approved > %q", file)}
	start := func() error { return nil }

	input := make(chan string, 1)
	input <- "approve previous"
	ctx, cancel := context.WithTimeout(context.Background(), 25*time.Millisecond)
	defer cancel()
	if result := execute(ctx, job, input, false, false, executor, start); result.Status != "denied" {
		t.Fatalf("stale reply accepted: %+v", result)
	}
	if _, err := os.Stat(file); !os.IsNotExist(err) {
		t.Fatalf("script ran without valid approval: %v", err)
	}
	autoFile := filepath.Join(home, "auto-approved")
	autoJob := Job{ID: "auto", Action: codeAction, Script: fmt.Sprintf("printf automatic > %q", autoFile)}
	if result := execute(context.Background(), autoJob, nil, false, true, executor, start); result.Status != "ok" {
		t.Fatalf("auto-approved script failed: %+v", result)
	}
	if content, err := os.ReadFile(autoFile); err != nil || string(content) != "automatic" {
		t.Fatalf("auto-approved script did not run: %q %v", content, err)
	}
}
