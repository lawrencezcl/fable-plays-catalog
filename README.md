# Fable 玩法录

公开、可核验的 Claude Fable 5.2 / Claude Code Fable 5.2 用例知识库。站点是纯静态中文页面。摘要和详稿为原创转述，每条都链回来源，并尽量附上来源页截图。

## 本地预览

需要 Python 3。

```bash
cd /Users/lawrencezcl/Projects/threejs-hit-games/fable-plays-catalog
python3 scripts/build.py
python3 -m http.server 8765 --directory dist
```

浏览器打开：

- 首页：http://127.0.0.1:8765/
- 方法说明：http://127.0.0.1:8765/about.html
- 收藏：http://127.0.0.1:8765/saved.html

构建只读取 `data/catalog.json`，不会改写目录，也不会新增条目。详稿写在 `data/details/{slug}.json`，高清截图写在 `media/hd/{slug}.jpg`。这些文件陆续到达后，重新运行 `python3 scripts/build.py` 即可更新 `dist/`。

没有详稿的条目仍用同一套文章结构，展示目录字段，并标明「详稿整理中」。图片优先使用接近视口的高清来源页截图；过长的整页高清图会改用来源页视口截图；都没有时标明截图缺失。

## 目录

- `data/catalog.json`：已核验的 639 条结构化目录
- `data/details/`：逐条详稿，随整理进度增加
- `media/hd/`：高清来源页截图
- `media/screenshots/`：回退来源页截图
- `dist/`：生成后的静态站点
- `scripts/build.py`：页面生成
- `web/css/style.css`、`web/js/app.js`：站点样式与收藏、检索脚本

## Cloudflare 静态托管（稍后）

配置已写好，但现在不要发布。不要把 API token、GitHub token 或其他密钥写进仓库。

## 收录原则

- 来源必须点名 Fable 5.2
- 不编造条目
- 摘要不转载第三方正文
- 来源页截图只作为预览，失败时保留标明缺失的占位，不伪造原页画面
- 数量以当时能核验的公开材料为准
