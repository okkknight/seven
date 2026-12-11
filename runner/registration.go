package main

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"runtime"
)

func ensureRegistration(ctx context.Context, path string, cfg *Config, name string) error {
	if cfg.Registration != (Registration{}) {
		if cfg.ID == "" || cfg.Registration.Token == "" || cfg.RegisteredURL != cfg.BaseURL {
			return fmt.Errorf("saved device identity does not match this configuration")
		}
		info, err := os.Stat(path)
		if err != nil {
			return fmt.Errorf("check saved device configuration: %w", err)
		}
		if runtime.GOOS != "windows" && info.Mode().Perm()&0077 != 0 {
			return fmt.Errorf("saved device configuration is readable by other users; run chmod 600 %q", path)
		}
		fmt.Println("Using saved device registration.")
		return nil
	}
	if cfg.EnrollToken == "" {
		return fmt.Errorf("missing initial registration ticket; download a fresh package")
	}

	// Reserve a private file before consuming the one-time ticket.
	file, err := os.CreateTemp(filepath.Dir(path), ".runner-registration-")
	if err != nil {
		return fmt.Errorf("the Runner directory must be writable to save device registration: %w", err)
	}
	defer os.Remove(file.Name())
	defer file.Close()
	info := struct {
		Name      string `json:"name"`
		OS        string `json:"os"`
		Arch      string `json:"arch"`
		Transport string `json:"transport"`
		Reusable  bool   `json:"reusable"`
	}{name, runtime.GOOS, runtime.GOARCH, "websocket", true}
	status, err := call(ctx, http.MethodPost, cfg.BaseURL+"/runner/register", cfg.EnrollToken, info, &cfg.Registration)
	if status == http.StatusUnauthorized {
		return fmt.Errorf("this package has an invalid registration credential; download a current package")
	}
	if err != nil {
		return fmt.Errorf("initial registration failed: %w", err)
	}
	if cfg.ID == "" || cfg.Registration.Token == "" {
		return fmt.Errorf("invalid device registration response")
	}
	cfg.RegisteredURL = cfg.BaseURL
	cfg.EnrollToken = ""
	if err := json.NewEncoder(file).Encode(cfg); err != nil {
		return fmt.Errorf("save device configuration: %w", err)
	}
	if err := file.Sync(); err != nil {
		return fmt.Errorf("sync device configuration: %w", err)
	}
	if err := file.Close(); err != nil {
		return fmt.Errorf("close device configuration: %w", err)
	}
	if err := os.Rename(file.Name(), path); err != nil {
		return fmt.Errorf("replace runner.json: %w", err)
	}
	fmt.Println("Device registered and saved.")
	return nil
}
