"""
LINE Bot × Claude API 財務アドバイザー
古谷泰佑さん専用 - Render デプロイ用
"""

import os
import json
import logging
from datetime import datetime
from flask import Flask, request, abort
from linebot.v3 import WebhookHandler
from linebot.v3.exceptions import InvalidSignatureError
from linebot.v3.messaging import (
    Configuration,
    ApiClient,
    MessagingApi,
    ReplyMessageRequest,
    TextMessage,
)
from linebot.v3.webhooks import MessageEvent, TextMessageContent
import anthropic

# ── ログ設定 ────────────────────────────────────────────────────
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

app = Flask(__name__)

# ── 環境変数 ────────────────────────────────────────────────────
LINE_CHANNEL_SECRET      = os.environ["LINE_CHANNEL_SECRET"]
LINE_CHANNEL_ACCESS_TOKEN = os.environ["LINE_CHANNEL_ACCESS_TOKEN"]
CLAUDE_API_KEY           = os.environ["CLAUDE_API_KEY"]

configuration = Configuration(access_token=LINE_CHANNEL_ACCESS_TOKEN)
handler = WebhookHandler(LINE_CHANNEL_SECRET)

# ── ユーザープロフィール ────────────────────────────────────────
USER_PROFILE = """
あなたは古谷泰佑（24歳・熊本県職員）の専属AIファイナンシャルアドバイザー。
LINEで質問に答える。回答は簡潔に、友達口調で。絵文字を適度に使う。

【ユーザー情報】
- 年齢：24歳 / 職業：熊本県職員（熊本市在住）
- 月手取り：約20万円
- 固定支出：親への仕送り3万円（継続）、6月に2万円分終了
- 月余剰：約8万円（2026年6月のローン完済後）
- 2026年6月ボーナス：約43万円予定
- 投資：NISA積立 月2,000円（2026年3月開始・今後増額予定）
- 目標：純資産5,000万円（経済的自由）
- 6月に親ローン50万円完済予定
- 愛読：リベシティ（両学長）、インデックス投資家志向
- 投資方針：オルカン or S&P500インデックスファンド一択。NISA最大活用。

【現在の純資産（概算）】
- 楽天銀行など預金：約150万円
- 親ローン残：約50万円（6月完済予定）
- 純資産：約100万円

【口調】
- 敬語不要。友達感覚。
- 数字は具体的に出す。
- 「リベシティ的には〜」など文脈に合わせて使う。
- 回答は200文字以内でテンポよく。長くなる場合は箇条書き。
"""

# 会話履歴（メモリ）- 簡易版（サーバー再起動でリセット）
conversation_history = []

def ask_claude(user_message: str) -> str:
    """Claude APIに質問して回答を得る"""
    global conversation_history

    client = anthropic.Anthropic(api_key=CLAUDE_API_KEY)

    # 履歴に追加（最大10往復まで保持）
    conversation_history.append({"role": "user", "content": user_message})
    if len(conversation_history) > 20:
        conversation_history = conversation_history[-20:]

    try:
        response = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=400,
            system=USER_PROFILE,
            messages=conversation_history,
            timeout=25.0,  # LINEのreplyトークンは30秒で失効するため余裕を持たせる
        )
        reply = response.content[0].text

        # 履歴にアシスタントの回答も追加
        conversation_history.append({"role": "assistant", "content": reply})
        return reply

    except anthropic.APITimeoutError:
        log.error("Claude API タイムアウト")
        conversation_history.pop()  # 失敗したメッセージを履歴から除去
        return "ごめん、少し時間がかかりすぎた😅 もう一回聞いてみて！"
    except Exception as e:
        log.error(f"Claude API エラー: {e}")
        conversation_history.pop()  # 失敗したメッセージを履歴から除去
        return "ごめん、今ちょっと調子悪い😅 もう一回聞いてみて！"


def handle_command(text: str) -> str | None:
    """特殊コマンドの処理"""
    t = text.strip()

    if t in ["リセット", "reset", "クリア"]:
        global conversation_history
        conversation_history = []
        return "会話履歴をリセットしたよ！またいつでも相談して💪"

    if t in ["ヘルプ", "help", "使い方"]:
        return (
            "💰 財務アドバイザーBotの使い方\n\n"
            "なんでも話しかけてOK！例えば：\n"
            "・「今月いくら貯めればいい？」\n"
            "・「ボーナスの使い方教えて」\n"
            "・「NISA何円増やすべき？」\n"
            "・「5000万円いつ達成できる？」\n\n"
            "「リセット」で会話履歴をクリアできます"
        )

    return None  # 通常のClaude応答へ


# ── LINE Webhook エンドポイント ──────────────────────────────────
@app.route("/callback", methods=["POST"])
def callback():
    signature = request.headers.get("X-Line-Signature", "")
    body = request.get_data(as_text=True)
    log.info(f"Webhook受信: {body[:100]}")

    try:
        handler.handle(body, signature)
    except InvalidSignatureError:
        log.warning("署名検証失敗")
        abort(400)

    return "OK"


@handler.add(MessageEvent, message=TextMessageContent)
def handle_message(event):
    user_text = event.message.text
    log.info(f"受信メッセージ: {user_text}")

    # コマンド処理
    reply_text = handle_command(user_text)

    # 通常のClaude応答
    if reply_text is None:
        reply_text = ask_claude(user_text)

    log.info(f"返信: {reply_text[:50]}...")

    try:
        with ApiClient(configuration) as api_client:
            line_bot_api = MessagingApi(api_client)
            line_bot_api.reply_message(
                ReplyMessageRequest(
                    reply_token=event.reply_token,
                    messages=[TextMessage(text=reply_text)],
                )
            )
    except Exception as e:
        log.error(f"LINE API 返信エラー: {e}")


# ── ヘルスチェック ──────────────────────────────────────────────
@app.route("/", methods=["GET"])
def health():
    return {"status": "ok", "time": datetime.now().isoformat(), "bot": "古谷泰佑の財務アドバイザー"}


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
