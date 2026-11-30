// Copyright 2026 Alibaba Group
// Licensed under the Apache License, Version 2.0 (the "License");

// token-fingerprint prints SHA-256 prefixes of the stored tokens (never the
// raw values) so refresh rotation can be verified across rounds. Lab use only.
package main

import (
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"os"

	"github.com/DingTalk-Real-AI/dingtalk-workspace-cli/internal/auth"
	"github.com/DingTalk-Real-AI/dingtalk-workspace-cli/pkg/config"
)

func fp(s string) string {
	if s == "" {
		return "empty"
	}
	return fmt.Sprintf("%x", sha256.Sum256([]byte(s)))[:16]
}

func main() {
	data, err := auth.LoadTokenData(config.DefaultConfigDir())
	if err != nil {
		fmt.Fprintln(os.Stderr, "load token failed:", err)
		os.Exit(1)
	}
	out := map[string]any{
		"refresh_fp":     fp(data.RefreshToken),
		"access_fp":      fp(data.AccessToken),
		"refresh_exp_at": data.RefreshExpAt.UTC(),
		"access_exp_at":  data.ExpiresAt.UTC(),
	}
	if err := json.NewEncoder(os.Stdout).Encode(out); err != nil {
		os.Exit(1)
	}
}
