"""OpenCode session following and terminal synchronization."""

import time
import uuid
from copy import deepcopy

from skynet.domain.chat_data import tool_events_for_message
from skynet.providers.opencode.session_merge import select_follow_seed
from skynet.providers.opencode.sessions import project_session, projected_tool
from skynet.settings import is_opencode_agent_provider


class ProductSessionMixin:
    def _opencode_proxy_url(self) -> str:
        settings = getattr(self, "settings", None)
        if not isinstance(settings, dict):
            return ""
        return str(settings.get("proxy_url", "") or "")

    def _session_client(self, profile):
        factory = self.session_client_factory
        proxy_url = self._opencode_proxy_url()
        if proxy_url:
            try:
                return factory(
                    profile.get("url", ""), profile.get("api_key", ""),
                    proxy_url=proxy_url)
            except TypeError as exc:
                if "proxy_url" not in str(exc):
                    raise
        return factory(profile.get("url", ""), profile.get("api_key", ""))

    @staticmethod
    def _session_read_token(chat):
        """Identify the local state a session read started from."""
        if not isinstance(chat, dict):
            return None
        return (chat.get('updated'), chat.get('opencode_session_id'))

    def _follow_current_session(self, chat_id=None):
        if chat_id is None:
            chat = self.active_chat()
        else:
            chat = next(
                (item for item in self.chats
                 if isinstance(item, dict)
                 and str(item.get('id')) == str(chat_id)), None)
        connection_id = chat.get('connection_id', '') if chat else ''
        profile = next((deepcopy(item) for item in self.connections
                        if item.get('id') == connection_id), None)
        if profile is None:
            profile = deepcopy(self.selected_profile() or {})
        if not chat or not chat.get('opencode_session_id') or not is_opencode_agent_provider(profile):
            self.show_toast('Open an OpenCode session first.')
            return
        if self.request_for_chat(chat['id'])[0]:
            return
        cid, sid = chat['id'], chat['opencode_session_id']
        token = self._session_read_token(chat)
        self.show_status('Connecting…')
        def read():
            client = self._session_client(profile)
            session = client.get_session(sid)
            messages = client.session_messages(
                sid, cancelled=self.closing)
            projection = self._project_read_result(
                profile, session, messages, chat)
            return session, messages, projection

        def ready(result):
            if (self.closing() or not any(c['id'] == cid for c in self.chats)
                    or self.request_for_chat(cid)[0]):
                return
            if self._session_read_token(chat) != token:
                self.show_toast(
                    'The conversation changed while loading. Follow the session again.',
                    timeout=6000)
                return
            session, messages, projection = result
            if session is None:
                self.show_toast('The server session is unavailable.')
                return
            active = (self.active_chat() or {}).get('id') == cid
            self._import_session(
                profile, session, messages, activate=active, follow=False,
                projection=projection)
            if active:
                self._attach_current_session(chat_id=cid)
        self._run_read(read, ready)

    def _attach_current_session(self, chat_id=None):
        from skynet.providers import OpenCodeAgentWorker
        if chat_id is None:
            chat = self.active_chat()
        else:
            chat = next(
                (item for item in self.chats
                 if isinstance(item, dict)
                 and str(item.get('id')) == str(chat_id)), None)
        connection_id = chat.get('connection_id', '') if chat else ''
        profile = next((item for item in self.connections
                        if item.get('id') == connection_id), None)
        if profile is None:
            profile = self.selected_profile()
        if not chat or not is_opencode_agent_provider(profile) or not chat.get('opencode_session_id'):
            self.show_toast('Open an OpenCode session first.')
            return
        if self.request_for_chat(chat['id'])[0]:
            return
        request_id = str(uuid.uuid4())
        seed_index, seed = select_follow_seed(
            chat.get('messages') or [], include_local=True)
        if seed_index is not None:
            seed = self.conversations.pop_message_at(chat['id'], seed_index)
            if seed is None:
                seed_index = None
        else:
            seed = None
        try:
            worker = OpenCodeAgentWorker(
                profile, request_id, chat.get('model', ''), '',
                chat.get('project_root', ''), chat['opencode_session_id'],
                observe_only=True, proxy_url=self._opencode_proxy_url())
            worker.seed_observer_state(
                tool_events=tool_events_for_message(seed) if seed is not None else (),
                subagents=chat.get('subagents') or {},
            )
            self.requests[request_id] = {
                'kind': 'watch', 'chat_id': chat['id'], 'connection_id': profile['id'], 'connection_name': profile['name'],
                'model': chat.get('model', ''), 'content': (seed or {}).get('content', ''),
                'thinking': (seed or {}).get('thinking', ''), 'started_at': time.monotonic(), 'phase': 'Connecting',
                'execution_steps': deepcopy((seed or {}).get('execution_steps', [])),
                'tool_events': deepcopy((seed or {}).get('tool_events', [])),
                'metrics': deepcopy((seed or {}).get('metrics', {})),
                'seed_index': seed_index,
                'seed_server_message_id': (seed or {}).get('server_message_id', ''),
            }
            callback = getattr(self, 'work_changed', None)
            if callable(callback):
                callback()
            self.workers[request_id] = worker
            self.record_activity("started", "Following session", chat["id"], chat.get("model", ""))
            self.session_runtime.connect_session_worker(
                worker, self._on_chat_finished, self._on_chat_stopped)
            self._record_diagnostic('Following session', {'session': chat['opencode_session_id']})
            self.render_chat()
            self.session_runtime.activate_session()
            self.start_worker(worker)
        except Exception:  # boundary: best-effort
            self.requests.pop(request_id, None)
            self.workers.pop(request_id, None)
            if seed is not None:
                self.conversations.restore_message(chat['id'], seed, seed_index)
            raise


    @staticmethod
    def _projected_tool(part, root):
        return projected_tool(part, root)

    @staticmethod
    def _project_read_result(profile, session, messages, chat):
        if not isinstance(session, dict):
            return None
        return project_session(
            profile, session, messages,
            existing_messages=list(chat.get('messages') or ()),
            existing_model=chat.get('model', ''),
            existing_subagents=chat.get('subagents'),
        )

    def _on_chat_finished(self, request_id):
        request = deepcopy({key: self.requests.get(request_id, {}).get(key)
                            for key in ('chat_id', 'kind', 'connection_id')})
        self.session_runtime.finish_session(request_id)
        if request.get('kind') != 'watch' or self.closing():
            return
        chat = next((c for c in self.chats if c['id'] == request.get('chat_id')), None)
        profile = next((deepcopy(p) for p in self.connections if p['id'] == request.get('connection_id')), None)
        if not chat or not profile or not chat.get('opencode_session_id'):
            return
        cid, sid = chat['id'], chat['opencode_session_id']
        token = self._session_read_token(chat)

        def read():
            client = self._session_client(profile)
            session = client.get_session(sid)
            messages = client.session_messages(
                sid, cancelled=self.closing)
            projection = self._project_read_result(
                profile, session, messages, chat)
            return session, messages, projection

        def ready(result):
            session, messages, projection = result
            if (not self.closing() and session
                    and any(c['id'] == cid for c in self.chats)
                    and not self.request_for_chat(cid)[0]
                    and self._session_read_token(chat) == token):
                self._import_session(
                    profile, session, messages, activate=False, follow=False,
                    projection=projection)
        self._run_read(read, ready)


    def _on_chat_stopped(self, request_id):
        self.session_runtime.stop_session(request_id)
