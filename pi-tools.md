# Pi 工具套装初始化指南

## 1. 安装原始 Pi

如果 `pi` 已经可以运行，跳过本节。

```bash
npm install -g --ignore-scripts @earendil-works/pi-coding-agent
```

## 2. 安装外部 CLI

### ast-grep 和 CodeGraph

```bash
npm install -g --ignore-scripts \
  @ast-grep/cli \
  @colbymchenry/codegraph
```

### RTK

Linux/macOS 可使用官方安装器：

```bash
curl -fsSL https://raw.githubusercontent.com/rtk-ai/rtk/refs/heads/master/install.sh | sh
```

确认 `~/.local/bin` 位于 PATH；如未配置，将以下内容加入 shell profile：

```bash
export PATH="$HOME/.local/bin:$PATH"
```

Pi 通过扩展接入 RTK，不需要执行面向其他 Agent 的 `rtk init`。

### jq

Debian/Ubuntu：

```bash
sudo apt-get update
sudo apt-get install -y jq
```

macOS：

```bash
brew install jq
```

### CLI 验证

```bash
rtk --version
ast-grep --version
codegraph --version
jq --version
```

## 3. 安装 Pi 扩展

```bash
pi install npm:pi-mcp-adapter
pi install npm:@ff-labs/pi-fff
pi install npm:pi-subagents
pi install npm:pi-web-access
pi install npm:pi-rtk-optimizer
```

## 4. 配置 pi-web-access

创建`~/.pi/agent/web-search.json`

```json
{
  "provider": "openai",
  "workflow": "none",
  "tools": {
    "webSearch": {
      "enabled": true
    },
    "sourceCheck": {
      "enabled": false
    },
    "fetchContent": {
      "enabled": true
    },
    "getSearchContent": {
      "enabled": true
    }
  },
  "commands": {
    "websearch": {
      "enabled": false
    },
    "curator": {
      "enabled": false
    },
    "search": {
      "enabled": false
    },
    "google-account": {
      "enabled": false
    }
  },
  "image": {
    "enabled": false
  },
  "githubClone": {
    "enabled": false
  },
  "youtube": {
    "enabled": false
  },
  "video": {
    "enabled": false
  },
  "pdf": {
    "enabled": false
  },
  "fetchRouting": {
    "providers": ["http"],
    "allowRemoteHostedProviders": false
  },
  "ssrf": {
    "allowRanges": ["198.18.0.0/15"],
    "trustEnvProxy": false
  }
}
```

## 5. 配置 MCP

创建 `~/.pi/agent/mcp.json`：

```json
{
  "mcpServers": {
    "codegraph": {
      "command": "codegraph",
      "args": ["serve", "--mcp"],
      "directTools": true,
      "toolPrefix": "none"
    },
    "context7": {
      "url": "https://mcp.context7.com/mcp",
      "directTools": true,
      "toolPrefix": "none"
    }
  }
}
```
