// Copyright 2026 Alibaba Group
// Licensed under the Apache License, Version 2.0 (the "License");

// expire-token forces the stored access_token to look expired (refresh_token
// untouched) so the next `dws auth status` enters lockedRefresh. Lab use only.
package main

import (
	"fmt"
	"os"

	"github.com/DingTalk-Real-AI/dingtalk-workspace-cli/internal/auth"
	"github.com/DingTalk-Real-AI/dingtalk-workspace-cli/pkg/config"
)

func main() {
	if err := auth.MarkAccessTokenStale(config.DefaultConfigDir()); err != nil {
		fmt.Fprintln(os.Stderr, "expire token failed:", err)
		os.Exit(1)
	}
	fmt.Println("access token marked stale; next auth status will refresh")
}
