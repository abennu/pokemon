# Pokémon Champions ローカル検索アプリ + DB スターター

作成日: 2026-04-20

このパックは次の 2 つをまとめたものです。

1. **SQLite ベースのローカルDB**
2. **FastAPI + Jinja2 のローカル検索アプリ**

目的は、次の情報を **ローカル環境で検索しやすい形** にまとめることです。

- ポケモン基本情報
- タイプ由来の弱点 / 耐性
- 上位技構成 / 採用率
- アイテム / 特性 / EV 配分
- 育成論 / 強み・弱み / 対策
- Champions 固有の公式ルール

---

## 追加したもの

今回の版では、前のスターターに足りていなかった以下を追加しています。

- `src/pokechamp_db/`
  - DB ヘルパー
  - HTTP キャッシュ
  - 文字列正規化
  - Pikalytics / Game8 / 公式ページ用のベストエフォートパーサー
- `app/`
  - `FastAPI` アプリ本体
  - HTML テンプレート
  - CSS
- `run_local.py`
  - ローカル起動用
- `requirements.txt`
- `scripts/rebuild_search_docs.py`

---

## ディレクトリ

- `schema.sql`  SQLite スキーマ
- `data/pokemon_champions.db`  DB ファイル
- `src/pokechamp_db/`  共通ロジック
- `scripts/`  収集スクリプト群
- `app/`  Web アプリ
- `run_local.py`  開発起動

---

## セットアップ

DB ファイルは Git LFS で同梱しています。別 PC で clone する場合、先に Git LFS を有効化してください。

```bash
git lfs install
git lfs pull
```

```bash
cd pokemon_champions_local_app
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

- Python 3.11 で確認済みです。
- Python 3.8 では `dataclass(slots=True)` や `X | Y` 型ヒントを使っている箇所で動きません。

---

## DB 初期化

通常は同梱済みの `data/pokemon_champions.db` をそのまま使えます。作り直す場合だけ実行してください。

```bash
python scripts/init_db.py --db data/pokemon_champions.db --reset
```

---

## データ投入の最短ルート

### 1. 公式情報
```bash
python scripts/fetch_official_facts.py --db data/pokemon_champions.db
```

### 2. PokéAPI から基本情報を投入
最初は少量で確認するのがおすすめです。

```bash
python scripts/fetch_pokeapi_static.py --db data/pokemon_champions.db --limit 30 --offset 0
```

必要なら技・特性詳細も取れます。

```bash
python scripts/fetch_pokeapi_static.py --db data/pokemon_champions.db --limit 30 --fetch-ability-details --fetch-move-details
```

### 3. Pikalytics から最新メタを投入
```bash
python scripts/fetch_pikalytics_meta.py --db data/pokemon_champions.db --format championspreview --max-pokemon 20
```

### 4. Game8 の個別育成記事を投入
```bash
python scripts/fetch_game8_guides.py --db data/pokemon_champions.db --url https://game8.co/games/Pokemon-Champions/archives/592493
python scripts/fetch_game8_guides.py --db data/pokemon_champions.db --url https://game8.co/games/Pokemon-Champions/archives/595509
```

### 5. 検索用ドキュメント再構築
```bash
python scripts/rebuild_search_docs.py --db data/pokemon_champions.db
```

---

## アプリ起動

### 方法1
```bash
python run_local.py
```

### 方法2
```bash
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

起動後:

- Web UI: `http://127.0.0.1:8000/`
- API Docs: `http://127.0.0.1:8000/docs`
- Health: `http://127.0.0.1:8000/health`

---

## API

### 検索
```bash
curl "http://127.0.0.1:8000/api/search?q=Incineroar"
```

### 個別ポケモン
```bash
curl "http://127.0.0.1:8000/api/pokemon/Incineroar"
curl "http://127.0.0.1:8000/api/pokemon/ガオガエン"
```

返す内容:

- 基本情報
- 弱点 / 耐性
- 特性
- 最新スナップショットのメタ
  - usage
  - moves
  - items
  - abilities
  - spreads
  - teammates
  - counters
- ガイド記事 / ビルド
- 公式メモ

---

## 注意

- `fetch_game8_guides.py` と `fetch_pikalytics_meta.py` のパーサーは **best effort** です。
- ソースの書式が変わると抽出率が落ちます。
- ただし `raw_documents` に保存する前提なので、あとからパーサーだけ直せます。
- このアプリは **ローカルでまず使えること** を優先していて、認証や本格的なジョブ管理は入れていません。

---

## 次にやるとよい拡張

- 検索対象を `guide_articles` / `search_documents_fts` に広げる
- ポケモンごとの更新ボタンを付ける
- OP.GG など補助ソースの追加
- レギュレーションごとの legality 画面
- Tauri / Electron 化してデスクトップアプリ化
