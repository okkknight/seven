//go:build !darwin && !linux

package main

import "os/exec"

func setExecutionGroup(cmd *exec.Cmd) {}

func stopExecutionGroup(cmd *exec.Cmd) error { return nil }
