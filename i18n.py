"""All user-facing text, in Japanese and English.

Every string lives in :data:`STRINGS`; the two language tables must always carry
the same keys (a test enforces it). Japanese strings may use the recurring terms
``{TPA}``, ``{PLAYBOOK}`` and ``{TEMPLATE}``, which are filled once from
:data:`GLOSSARY` so the vocabulary stays consistent across the whole UI.
"""

from __future__ import annotations

import os

LANG_NAMES = {"ja": "日本語", "en": "English"}
DEFAULT_LANG = "ja"

_STATE = {"lang": DEFAULT_LANG}


class _SafeDict(dict):
    """Leave unknown placeholders untouched instead of raising."""

    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def glossary() -> dict[str, str]:
    """Japanese terms that recur in almost every string."""
    company = os.getenv("COMPANY_NAME") or "Company"
    return {
        "TPA": "医療機関契約書",
        "PLAYBOOK": "プレイブック",
        "TEMPLATE": f"{company}テンプレート",
    }


def get_lang() -> str:
    """Current UI language, defaulting to Japanese.

    Streamlit keeps the choice in ``st.session_state["lang"]``; when Streamlit
    is not installed (tests, jobs) the module-level value is used.
    """
    try:  # pragma: no cover - the import is present in the deployed app
        import streamlit as st

        lang = st.session_state.get("lang")
        if lang in LANG_NAMES:
            return lang
    except Exception:
        pass
    return str(_STATE["lang"])


def set_lang(lang: str) -> None:
    if lang not in LANG_NAMES:
        raise ValueError(f"unsupported language: {lang}")
    _STATE["lang"] = lang


def t(key: str, **values: object) -> str:
    """Translate ``key`` for the current language and fill placeholders."""
    lang = get_lang()
    text = STRINGS.get(lang, {}).get(key)
    if text is None:
        text = STRINGS["en"].get(key, key)
    data: dict[str, object] = {}
    if lang == "ja":
        data.update(glossary())
    data.update(values)
    return text.format_map(_SafeDict(data))


STRINGS: dict[str, dict[str, str]] = {
    "en": {
        # Global
        "page_title": "Agreement Review",
        "app_title": "AI Agreement Review",
        "missing_env": "Required configuration is missing: {names}",
        "nav_label": "Menu",
        "nav_single": "Single contract review",
        "nav_playbook": "Playbook generation",
        "nav_compare": "Checksheet comparison",
        "about_title": "About this tool",
        "about_body": (
            "This tool reviews third-party agreements against the company's own "
            "checksheet. Upload a contract to ask questions about it, generate a "
            "checksheet from a standard template, or compare a contract with an "
            "approved checksheet and receive the findings as Word comments."
        ),
        "overview_title": "Overview",
        "overview_body": (
            "Checksheet generation and comparison run as background jobs. You will "
            "receive an email when the result is ready; documents stay in SharePoint."
        ),
        "language_label": "Language",
        "logged_in_as": "Logged in as: {user}",
        "user_missing": "Could not identify the signed-in user. Please contact support.",
        "open_folder": "Open folder",
        "feedback_rating": "Rating (1 to 5)",
        "user_manual": "User manual",
        "developer": "Developer",
        "support_title": "Support",
        # Feedback
        "feedback_title": "Feedback",
        "feedback_name": "Name",
        "feedback_text": "Feedback",
        "feedback_stars": "Rating",
        "feedback_submit": "Submit",
        "feedback_thanks": "Thank you. Your feedback has been recorded.",
        "feedback_error": "The feedback could not be saved. Please try again later.",
        "feedback_followup": "What was unclear? A short note helps us improve.",
        "fb_prompt": "Was this answer useful?",
        "fb_thanks": "Thank you for the rating.",
        "fb_error": "The rating could not be saved.",
        # Single contract review
        "head_single": "Single contract review",
        "upload_documents": "Upload an agreement (PDF or DOCX)",
        "upload_ok": "The agreement has been loaded.",
        "summary_headline": "Summary",
        "what_to_know": "What would you like to know?",
        "learn_more": "Ask a follow-up question",
        "btn_summarize": "Summarize",
        "btn_services": "Services",
        "btn_termination": "Term & termination",
        "btn_payment": "Payment",
        "btn_liability": "Liability",
        "btn_indemnification": "Indemnification",
        "btn_exclusivity": "Exclusivity",
        "btn_confidentiality": "Confidentiality",
        "btn_data_protection": "Data protection",
        "q_summarize": (
            "Summarize the key clauses of this agreement and include the clause numbers."
        ),
        "q_services": "What services does this agreement cover, and what are the deliverables?",
        "q_termination": (
            "Answer these four questions separately: (1) what is the term of the "
            "agreement; (2) what notice is required to terminate; (3) what are the "
            "termination-for-convenience terms and conditions; (4) can either party "
            "terminate for convenience?"
        ),
        "q_payment": "What are the payment terms, fees and invoicing rules?",
        "q_liability": "How is liability limited or capped, and what is excluded?",
        "q_indemnification": "What indemnification obligations does each party have?",
        "q_exclusivity": "Is there an exclusivity or non-compete obligation?",
        "q_confidentiality": "What confidentiality obligations apply, and for how long?",
        "q_data_protection": "What data-protection and personal-information obligations apply?",
        "q_follow_up": "What else should I check in this agreement?",
        "what_else": "What else would you like to know?",
        "chat_placeholder": "Ask a question about the agreement",
        "need_document": "Upload an agreement first.",
        "no_relevant_info": "No relevant information was found in this agreement.",
        "btn_home": "Home",
        "error_generic": "Something went wrong. Please try again later.",
        "processing": "Working…",
        # Playbook
        "head_playbook": "Playbook generation",
        "pw_prompt": "Enter the administrator password.",
        "pw_label": "Password",
        "pw_incorrect": "The password is not correct.",
        "btn_login": "Log in",
        "btn_logout": "Log out",
        "choose_action": "Choose an action",
        "act_create": "Create a checksheet",
        "act_finalize": "Register a finalized checksheet",
        "template_upload": "Upload a template (DOCX or PDF)",
        "template_select": "Select a template",
        "template_stored": "The template has been saved.",
        "confirm_template": "I have checked the template and the output folder.",
        "btn_generate": "Generate checksheet",
        "btn_register": "Register",
        "finalize_title": "Register a finalized checksheet",
        "finalize_upload": "Upload the finalized checksheet",
        "finalize_ok": "The finalized checksheet has been registered.",
        "playbook_output": "The generated checksheet will be saved here: {link}",
        "playbook_output_help": "You will receive an email when it is ready.",
        # Compare
        "head_compare": "Checksheet comparison",
        "tpa_upload": "Upload a TPA (DOCX only)",
        "tpa_select": "Select a TPA",
        "tpa_unsupported_type": "Only .docx files are supported for TPAs.",
        "tpa_unsupported_select": "The selected file is not a .docx file.",
        "playbook_select": "Select a finalized checksheet",
        "playbook_select_help": "Only checksheets approved by an administrator are listed.",
        "confirm_compare": "I have checked the TPA and the checksheet.",
        "btn_compare": "Run comparison",
        "compare_started": "The comparison has started. You will receive an email when it is done.",
        "compare_output": "The reviewed document will be saved here: {link}",
        "compare_output_help": "Findings are added to the agreement as Word comments.",
        # Shared
        "no_files": "No files found.",
        "file_uploaded": "The file has been uploaded.",
        "enter_email_heading": "Notification email",
        "email_label": "Email address",
        "email_invalid": "Enter a valid email address.",
        "email_not_ascii": "Use half-width ASCII characters for the email address.",
        "job_started": "The job has started. You will receive an email when it is done.",
        "job_start_failed": "The job could not be started.",
        "job_start_failed_contact": "Please contact support ({contact}).",
        "choose_file": "Choose a file.",
        "upload_failed": "The file could not be uploaded.",
    },
    "ja": {
        # Global
        "page_title": "契約レビュー",
        "app_title": "AI契約レビュー",
        "missing_env": "必須の設定が不足しています: {names}",
        "nav_label": "メニュー",
        "nav_single": "単一契約レビュー",
        "nav_playbook": "プレイブック作成",
        "nav_compare": "チェックシート比較",
        "about_title": "このツールについて",
        "about_body": (
            "本ツールは、第三者との契約書を自社のチェックシートに照らしてレビューします。"
            "契約書をアップロードして質問する、標準テンプレートからチェックシートを作成する、"
            "確定版チェックシートと契約書を比較して指摘をWordのコメントとして受け取る、"
            "という3つの機能を提供します。"
        ),
        "overview_title": "概要",
        "overview_body": (
            "チェックシートの作成と比較はバックグラウンドで実行されます。"
            "完了するとメールでお知らせします。書類はSharePointに保存されます。"
        ),
        "language_label": "言語",
        "logged_in_as": "ログイン中: {user}",
        "user_missing": (
            "ログイン中のユーザーを確認できませんでした。サポートまでお問い合わせください。"
        ),
        "open_folder": "フォルダーを開く",
        "feedback_rating": "評価（1〜5）",
        "user_manual": "ユーザーマニュアル",
        "developer": "開発者",
        "support_title": "サポート",
        # Feedback
        "feedback_title": "フィードバック",
        "feedback_name": "お名前",
        "feedback_text": "ご意見・ご感想",
        "feedback_stars": "評価",
        "feedback_submit": "送信",
        "feedback_thanks": "フィードバックを送信しました。ありがとうございます。",
        "feedback_error": "フィードバックを保存できませんでした。時間をおいて再度お試しください。",
        "feedback_followup": "どの点が分かりにくかったか、差し支えなければお教えください。",
        "fb_prompt": "この回答はお役に立ちましたか？",
        "fb_thanks": "ご評価ありがとうございます。",
        "fb_error": "ご評価を保存できませんでした。",
        # Single contract review
        "head_single": "単一契約レビュー",
        "upload_documents": "契約書をアップロード（PDF / DOCX）",
        "upload_ok": "契約書を読み込みました。",
        "summary_headline": "要約",
        "what_to_know": "知りたいことを選んでください。",
        "learn_more": "追加の質問をする",
        "btn_summarize": "要約",
        "btn_services": "業務内容",
        "btn_termination": "契約期間・終了",
        "btn_payment": "支払",
        "btn_liability": "責任",
        "btn_indemnification": "補償",
        "btn_exclusivity": "専属性",
        "btn_confidentiality": "秘密保持",
        "btn_data_protection": "データ保護",
        "q_summarize": "この契約の主要な条項を、条項番号を付けて要約してください。",
        "q_services": "この契約の対象となる業務と成果物は何ですか。",
        "q_termination": (
            "次の4点に分けて回答してください。(1) 契約期間はいつからいつまでか、"
            "(2) 終了に必要な通知は何か、(3) 任意終了の条件は何か、"
            "(4) いずれの当事者も任意に終了できるか。"
        ),
        "q_payment": "支払条件、対価、請求のルールはどのようになっていますか。",
        "q_liability": "責任の範囲・上限・免責はどのように定められていますか。",
        "q_indemnification": "各当事者の補償義務はどのように定められていますか。",
        "q_exclusivity": "専属性または競業避止の義務はありますか。",
        "q_confidentiality": "秘密保持義務の内容と期間はどのようになっていますか。",
        "q_data_protection": "データ保護および個人情報に関する義務はどのように定められていますか。",
        "q_follow_up": "この契約でほかに確認すべき点はありますか。",
        "what_else": "ほかに知りたいことはありますか？",
        "chat_placeholder": "契約書について質問してください",
        "need_document": "先に契約書をアップロードしてください。",
        "no_relevant_info": "この契約書には関連する情報が見つかりませんでした。",
        "btn_home": "ホームに戻る",
        "error_generic": "エラーが発生しました。時間をおいて再度お試しください。",
        "processing": "処理中です…",
        # Playbook
        "head_playbook": "{PLAYBOOK}作成",
        "pw_prompt": "管理者パスワードを入力してください。",
        "pw_label": "パスワード",
        "pw_incorrect": "パスワードが正しくありません。",
        "btn_login": "ログイン",
        "btn_logout": "ログアウト",
        "choose_action": "操作を選択",
        "act_create": "{PLAYBOOK}（チェックシート）を作成",
        "act_finalize": "確定版チェックシートを登録",
        "template_upload": "{TEMPLATE}をアップロード（DOCX / PDF）",
        "template_select": "テンプレートを選択",
        "template_stored": "テンプレートを保存しました。",
        "confirm_template": "テンプレートと出力先を確認しました。",
        "btn_generate": "チェックシートを生成",
        "btn_register": "登録",
        "finalize_title": "確定版{PLAYBOOK}の登録",
        "finalize_upload": "確定版チェックシートをアップロード",
        "finalize_ok": "確定版チェックシートを登録しました。",
        "playbook_output": "生成されたチェックシートはこちらに保存されます: {link}",
        "playbook_output_help": "準備ができ次第、メールでお知らせします。",
        # Compare
        "head_compare": "チェックシート比較",
        "tpa_upload": "{TPA}をアップロード（DOCXのみ）",
        "tpa_select": "{TPA}を選択",
        "tpa_unsupported_type": "{TPA}は .docx のみ対応しています。",
        "tpa_unsupported_select": "選択したファイルは .docx ではありません。",
        "playbook_select": "確定版チェックシートを選択",
        "playbook_select_help": "管理者が確定したチェックシートのみ表示されます。",
        "confirm_compare": "{TPA}とチェックシートを確認しました。",
        "btn_compare": "比較を実行",
        "compare_started": "比較処理を開始しました。完了するとメールでお知らせします。",
        "compare_output": "レビュー結果はこちらに保存されます: {link}",
        "compare_output_help": "指摘はWordのコメントとして契約書に追記されます。",
        # Shared
        "no_files": "ファイルがありません。",
        "file_uploaded": "ファイルをアップロードしました。",
        "enter_email_heading": "通知先メールアドレス",
        "email_label": "メールアドレス",
        "email_invalid": "メールアドレスの形式が正しくありません。",
        "email_not_ascii": "メールアドレスは半角英数字で入力してください。",
        "job_started": "処理を開始しました。完了するとメールでお知らせします。",
        "job_start_failed": "処理を開始できませんでした。",
        "job_start_failed_contact": "サポート（{contact}）までお問い合わせください。",
        "choose_file": "ファイルを選択してください。",
        "upload_failed": "ファイルをアップロードできませんでした。",
    },
}
