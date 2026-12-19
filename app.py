"""Streamlit entrypoint: single-contract review, checksheet generation, comparison.

The app never runs a long job itself. It uploads files to SharePoint, triggers a
Databricks job and shows where the result will appear. All text comes from
``i18n``; all SharePoint access goes through ``core.graph``.
"""

from __future__ import annotations

import os
from urllib.parse import quote

import streamlit as st

import i18n
from core.chat import ChatError, query_llm, summary_headline
from core.config import ConfigError, Settings, email_error, load_settings
from core.doc_extract import ExtractionError, extract_for_review
from core.feedback import FeedbackError, append_feedback
from core.graph import GraphClient, GraphError, join_path, user_folder
from core.jobs import trigger_job

# Questions sent to the model are always English; the button label is translated.
QUESTIONS = {
    "summarize": "Summarize the key clauses of this agreement and include the clause numbers.",
    "services": "What services does this agreement cover, and what are the deliverables?",
    "termination": (
        "Answer these four questions separately: (1) what is the term of the agreement; "
        "(2) what notice is required to terminate; (3) what are the termination-for-"
        "convenience terms and conditions; (4) can either party terminate for convenience?"
    ),
    "payment": "What are the payment terms, fees and invoicing rules?",
    "liability": "How is liability limited or capped, and what is excluded?",
    "indemnification": "What indemnification obligations does each party have?",
    "exclusivity": "Is there an exclusivity or non-compete obligation?",
    "confidentiality": "What confidentiality obligations apply, and for how long?",
    "data_protection": "What data-protection and personal-information obligations apply?",
}
QUESTION_KEYS = [
    ("summarize", "btn_summarize"),
    ("services", "btn_services"),
    ("termination", "btn_termination"),
    ("payment", "btn_payment"),
    ("liability", "btn_liability"),
    ("indemnification", "btn_indemnification"),
    ("exclusivity", "btn_exclusivity"),
    ("confidentiality", "btn_confidentiality"),
    ("data_protection", "btn_data_protection"),
]


def get_username(headers=None, env=None) -> str:
    """Signed-in user from the reverse proxy, or ``APP_USERNAME`` for local runs."""
    env = env if env is not None else os.environ
    if env.get("APP_USERNAME"):
        return env["APP_USERNAME"].strip()
    headers = headers if headers is not None else dict(st.context.headers)
    lowered = {str(key).lower(): value for key, value in headers.items()}
    for name in ("x-forwarded-user", "x-ms-client-principal-name", "x-auth-request-user"):
        value = (lowered.get(name) or "").strip()
        if value:
            return value
    for name in ("x-ms-client-principal", "x-ms-client-principal-id"):
        value = (lowered.get(name) or "").strip()
        if value.startswith("{"):
            import json

            try:
                user = json.loads(value).get("user")
            except ValueError:
                user = None
            if user:
                return str(user).strip()
    return ""


def make_graph(settings: Settings) -> GraphClient:
    return GraphClient(
        tenant_id=settings.tenant_id,
        client_id=settings.client_id,
        client_secret=settings.client_secret,
        hostname=settings.sharepoint_hostname,
        site_name=settings.site_name,
        site_relative_path=settings.site_relative_path,
        project_root=settings.project_root,
        api_base=settings.graph_api_base,
        verify=settings.ssl_cert_file or True,
    )


def folder_url(settings: Settings, path: str) -> str:
    relative = quote(join_path(path), safe="/")
    return f"{settings.site_url.rstrip('/')}/Shared%20Documents/{relative}"


def labeled(text: str) -> None:
    """Translated label above a widget with a fixed, hidden label."""
    st.markdown(f"**{text}**")


def radio(options: list[str], labels: dict[str, str], key: str) -> str:
    return st.radio(
        " ",
        options,
        format_func=lambda value: labels[value],
        key=key,
        label_visibility="collapsed",
    )


def store_upload(graph: GraphClient, folder: str, upload) -> None:
    graph.upload(folder, upload.name, upload.getvalue())


def contact_text(settings: Settings) -> str:
    name = settings.support_contact_name or "Support"
    email = settings.support_contact_email or ""
    return f"{name} ({email})" if email else name


def render_sidebar(settings: Settings, username: str) -> str:
    with st.sidebar:
        if settings.logo_url:
            st.image(settings.logo_url, width=140)
        labeled(i18n.t("language_label"))
        lang = st.radio(
            " ",
            list(i18n.LANG_NAMES),
            format_func=lambda code: i18n.LANG_NAMES[code],
            index=list(i18n.LANG_NAMES).index(i18n.get_lang()),
            key="lang",
            label_visibility="collapsed",
        )
        i18n.set_lang(lang)
        labeled(i18n.t("nav_label"))
        page = radio(
            ["single", "playbook", "compare"],
            {
                "single": i18n.t("nav_single"),
                "playbook": i18n.t("nav_playbook"),
                "compare": i18n.t("nav_compare"),
            },
            "nav",
        )
        st.caption(i18n.t("logged_in_as", user=username))
        if settings.user_manual_url:
            st.link_button(i18n.t("user_manual"), settings.user_manual_url)
        with st.expander(i18n.t("about_title")):
            st.write(i18n.t("about_body"))
        with st.expander(i18n.t("overview_title")):
            st.write(i18n.t("overview_body"))
        if settings.support_contact_email:
            st.caption(f"{i18n.t('support_title')}: {contact_text(settings)}")
    return page


def _reset_review() -> None:
    st.session_state["document_text"] = ""
    st.session_state["document_name"] = ""
    st.session_state["messages"] = []
    st.session_state["summary"] = {}
    st.session_state["thumb"] = None


def _answer(question: str, shown: str, settings: Settings, graph: GraphClient) -> None:
    document = st.session_state.get("document_text", "")
    if not document:
        st.warning(i18n.t("need_document"))
        return
    with st.spinner(i18n.t("processing")):
        try:
            answer = query_llm(question, document, settings, i18n.get_lang())
        except ChatError:
            st.error(i18n.t("error_generic"))
            return
    if not answer:
        st.info(i18n.t("no_relevant_info"))
        return
    st.session_state.setdefault("messages", []).extend(
        [{"role": "user", "content": shown}, {"role": "assistant", "content": answer}]
    )


def _feedback_form(settings: Settings, graph: GraphClient) -> None:
    with st.expander(i18n.t("feedback_title")):
        name = st.text_input(i18n.t("feedback_name"), key="feedback_name")
        text = st.text_area(i18n.t("feedback_text"), key="feedback_text")
        stars = st.slider(i18n.t("feedback_rating"), 1, 5, 3, key="feedback_stars")
        if st.button(i18n.t("feedback_submit"), key="feedback_submit"):
            if not text.strip():
                st.error(i18n.t("feedback_error"))
                return
            try:
                append_feedback(
                    graph,
                    settings.feedback_folder,
                    name.strip(),
                    text.strip(),
                    stars,
                )
            except FeedbackError:
                st.error(i18n.t("feedback_error"))
            else:
                st.success(i18n.t("feedback_thanks"))


def single_review(settings: Settings, graph: GraphClient) -> None:
    st.header(i18n.t("head_single"))
    upload = st.file_uploader(
        i18n.t("upload_documents"),
        type=["pdf", "docx"],
        key="single_upload",
    )
    if upload is not None and upload.name != st.session_state.get("document_name"):
        _reset_review()
        with st.spinner(i18n.t("processing")):
            try:
                text = extract_for_review(
                    upload.getvalue(),
                    upload.name,
                    settings.azure_di_endpoint,
                    settings.azure_di_key,
                )
            except ExtractionError:
                st.error(i18n.t("error_generic"))
                return
        st.session_state["document_text"] = text
        st.session_state["document_name"] = upload.name
        st.success(i18n.t("upload_ok"))

    document = st.session_state.get("document_text", "")
    if not document:
        st.caption(i18n.t("need_document"))
        return

    lang = i18n.get_lang()
    summaries = st.session_state.setdefault("summary", {})
    if lang not in summaries:
        with st.spinner(i18n.t("processing")):
            try:
                summaries[lang] = summary_headline(document, settings, lang)
            except ChatError:
                summaries[lang] = ""
    if summaries[lang]:
        st.subheader(i18n.t("summary_headline"))
        st.write(summaries[lang])

    st.subheader(i18n.t("what_to_know"))
    for row_start in (0, 5):
        columns = st.columns(5)
        for column, (question_key, label_key) in zip(
            columns, QUESTION_KEYS[row_start : row_start + 5], strict=False
        ):
            if column.button(i18n.t(label_key), key=f"ask_{question_key}"):
                _answer(QUESTIONS[question_key], i18n.t(label_key), settings, graph)

    for message in st.session_state.get("messages", []):
        with st.chat_message(message["role"]):
            st.markdown(message["content"])

    if prompt := st.chat_input(i18n.t("chat_placeholder")):
        _answer(prompt, prompt, settings, graph)
        st.rerun()

    if st.session_state.get("messages"):
        st.caption(i18n.t("fb_prompt"))
        thumbs = st.columns(2)
        if thumbs[0].button("👍", key="thumb_up"):
            st.session_state["thumb"] = "up"
            st.success(i18n.t("fb_thanks"))
        if thumbs[1].button("👎", key="thumb_down"):
            st.session_state["thumb"] = "down"
            st.info(i18n.t("feedback_followup"))
        st.subheader(i18n.t("learn_more"))
        _feedback_form(settings, graph)

    if st.button(i18n.t("btn_home"), key="home"):
        st.session_state.clear()
        st.rerun()


def _admin_gate(settings: Settings) -> bool:
    if st.session_state.get("admin_authenticated"):
        return True
    labeled(i18n.t("pw_prompt"))
    password = st.text_input(
        " ", type="password", key="admin_password", label_visibility="collapsed"
    )
    if st.button(i18n.t("btn_login"), key="admin_login"):
        if password == settings.admin_password:
            st.session_state["admin_authenticated"] = True
            st.rerun()
        else:
            st.error(i18n.t("pw_incorrect"))
    return False


def playbook_section(settings: Settings, graph: GraphClient, username: str) -> None:
    st.header(i18n.t("head_playbook"))
    if not _admin_gate(settings):
        return
    if st.button(i18n.t("btn_logout"), key="admin_logout"):
        st.session_state["admin_authenticated"] = False
        st.rerun()

    action = radio(
        ["create", "finalize"],
        {"create": i18n.t("act_create"), "finalize": i18n.t("act_finalize")},
        "playbook_action",
    )
    template_folder = user_folder(username, settings.template_folder_name)
    playbook_folder = user_folder(username, settings.playbook_folder_name)

    if action == "create":
        upload = st.file_uploader(
            i18n.t("template_upload"), type=["docx", "pdf"], key="template_upload"
        )
        if upload is not None:
            try:
                store_upload(graph, template_folder, upload)
            except GraphError:
                st.error(i18n.t("upload_failed"))
            else:
                st.success(i18n.t("template_stored"))
        try:
            files = graph.list_files(template_folder)
        except GraphError:
            files = []
        if not files:
            st.caption(i18n.t("no_files"))
            return
        labeled(i18n.t("template_select"))
        template = st.selectbox(" ", files, key="template_select", label_visibility="collapsed")
        labeled(i18n.t("enter_email_heading"))
        email = st.text_input(
            " ", key="template_email", label_visibility="collapsed", placeholder="name@example.com"
        )
        confirmed = st.checkbox(i18n.t("confirm_template"), key="template_confirm")
        problem = email_error(email, settings.allowed_email_domain) if email else "email_invalid"
        if email and problem:
            st.error(i18n.t(problem))
        ready = bool(template) and problem is None and confirmed
        if st.button(i18n.t("btn_generate"), disabled=not ready, key="generate"):
            run_id = trigger_job(
                instance=settings.databricks_instance,
                token=settings.databricks_token,
                job_id=settings.job_id_playbook_generation,
                params={
                    "template_sharepoint_path": template,
                    "email": email.strip(),
                    "username_ws": username,
                },
            )
            if run_id is None:
                st.error(
                    i18n.t("job_start_failed")
                    + " "
                    + i18n.t("job_start_failed_contact", contact=contact_text(settings))
                )
            else:
                st.success(i18n.t("job_started"))
                st.markdown(i18n.t("playbook_output", link=folder_url(settings, playbook_folder)))
                st.caption(i18n.t("playbook_output_help"))
    else:
        st.subheader(i18n.t("finalize_title"))
        upload = st.file_uploader(i18n.t("finalize_upload"), type=["docx"], key="finalize_upload")
        if upload is not None and st.button(i18n.t("btn_register"), key="finalize"):
            try:
                graph.upload(settings.finalized_playbook_folder, upload.name, upload.getvalue())
            except GraphError:
                st.error(i18n.t("upload_failed"))
            else:
                st.success(i18n.t("finalize_ok"))
                st.markdown(
                    i18n.t(
                        "compare_output",
                        link=folder_url(settings, settings.finalized_playbook_folder),
                    )
                )


def compare_section(settings: Settings, graph: GraphClient, username: str) -> None:
    st.header(i18n.t("head_compare"))
    tpa_folder = user_folder(username, settings.tpa_folder_name)
    commented_folder = user_folder(username, settings.commented_folder_name)

    upload = st.file_uploader(i18n.t("tpa_upload"), type=["docx"], key="tpa_upload")
    if upload is not None:
        if not upload.name.lower().endswith(".docx"):
            st.error(i18n.t("tpa_unsupported_type"))
        else:
            try:
                store_upload(graph, tpa_folder, upload)
            except GraphError:
                st.error(i18n.t("upload_failed"))
            else:
                st.success(i18n.t("file_uploaded"))

    try:
        tpa_files = [
            name for name in graph.list_files(tpa_folder) if name.lower().endswith(".docx")
        ]
        playbooks = graph.list_files(settings.finalized_playbook_folder)
    except GraphError:
        tpa_files, playbooks = [], []
    if not tpa_files:
        st.caption(i18n.t("no_files"))
        return
    if not playbooks:
        st.caption(i18n.t("no_files"))
        return

    labeled(i18n.t("tpa_select"))
    tpa = st.selectbox(" ", tpa_files, key="tpa_select", label_visibility="collapsed")
    labeled(i18n.t("playbook_select"))
    playbook = st.selectbox(" ", playbooks, key="playbook_select", label_visibility="collapsed")
    st.caption(i18n.t("playbook_select_help"))
    labeled(i18n.t("enter_email_heading"))
    email = st.text_input(
        " ", key="compare_email", label_visibility="collapsed", placeholder="name@example.com"
    )
    confirmed = st.checkbox(i18n.t("confirm_compare"), key="compare_confirm")
    problem = email_error(email, settings.allowed_email_domain) if email else "email_invalid"
    if email and problem:
        st.error(i18n.t(problem))
    if not tpa.lower().endswith(".docx"):
        st.error(i18n.t("tpa_unsupported_select"))
        return
    ready = problem is None and confirmed
    if st.button(i18n.t("btn_compare"), disabled=not ready, key="compare"):
        run_id = trigger_job(
            instance=settings.databricks_instance,
            token=settings.databricks_token,
            job_id=settings.job_id_tpa_comparison,
            params={
                "playbook_sharepoint_path": playbook,
                "third_party_agreement_sharepoint_path": tpa,
                "email": email.strip(),
                "username_ws": username,
            },
        )
        if run_id is None:
            st.error(
                i18n.t("job_start_failed")
                + " "
                + i18n.t("job_start_failed_contact", contact=contact_text(settings))
            )
        else:
            st.success(i18n.t("compare_started"))
            st.markdown(i18n.t("compare_output", link=folder_url(settings, commented_folder)))
            st.caption(i18n.t("compare_output_help"))


def main() -> None:
    st.set_page_config(
        page_title=i18n.t("page_title"),
        page_icon="📄",
        layout="wide",
    )
    try:
        settings = load_settings()
    except ConfigError as exc:
        st.error(i18n.t("missing_env", names=", ".join(exc.missing)))
        st.stop()
        return

    username = get_username()
    if not username:
        st.error(i18n.t("user_missing"))
        st.stop()
        return

    graph = make_graph(settings)
    st.title(i18n.t("app_title"))
    page = render_sidebar(settings, username)
    if page == "single":
        single_review(settings, graph)
    elif page == "playbook":
        playbook_section(settings, graph, username)
    else:
        compare_section(settings, graph, username)


if __name__ == "__main__":
    main()
