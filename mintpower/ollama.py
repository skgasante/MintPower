"""Explicit requests to a running loopback Ollama service."""

import http.client
import json
import threading

from gi.repository import GLib, Gtk

from .tools import button, copy, text


def request(endpoint, payload=None):
    connection = http.client.HTTPConnection("127.0.0.1", 11434, timeout=90 if payload else 5)
    try:
        connection.request("POST" if payload else "GET", endpoint,
                           body=json.dumps(payload) if payload else None,
                           headers={"Content-Type": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError(f"Ollama returned HTTP {response.status}.")
        raw = response.read(1048577)
        if len(raw) > 1048576:
            raise ValueError("Ollama returned more than 1 MiB.")
        return json.loads(raw)
    finally:
        connection.close()


def local_names(payload):
    return [item["name"] for item in payload.get("models", [])
            if isinstance(item.get("name"), str) and isinstance(item.get("size"), int)
            and item["size"] > 0 and "cloud" not in item["name"].casefold()
            and not item.get("remote_host") and not item.get("remote_model")]


def ollama(app, window, box):
    window.set_default_size(550, 510)
    status = text("Refresh installed models before sending a prompt. Uses 127.0.0.1 only.")
    models = Gtk.ComboBoxText()
    prompt = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR)
    answer = Gtk.TextView(editable=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
    active = False

    def work(operation, callback):
        nonlocal active
        if active:
            return
        active = True
        refresh_button.set_sensitive(False)
        send.set_sensitive(False)
        status.set_text("Waiting for Ollama…")

        def worker():
            try:
                value = operation()
                error = None
            except (OSError, ValueError, http.client.HTTPException) as exc:
                value, error = None, str(exc)
            GLib.idle_add(done, value, error)

        def done(value, error):
            nonlocal active
            active = False
            if window.get_application():
                refresh_button.set_sensitive(True)
                send.set_sensitive(bool(models.get_active_text()))
                if error:
                    status.set_text(error)
                else:
                    callback(value)
            return GLib.SOURCE_REMOVE

        threading.Thread(target=worker, daemon=True).start()

    def refresh(_):
        def results(names):
            models.remove_all()
            for name in names:
                models.append_text(name)
            models.set_active(0)
            send.set_sensitive(bool(names))
            status.set_text("Select a model and enter a prompt." if names else "No installed local models were listed.")
        work(lambda: local_names(request("/api/tags")), results)

    def generate(_):
        model = models.get_active_text()
        source = prompt.get_buffer()
        query = source.get_text(*source.get_bounds(), True).strip()
        if not model or not query or len(query) > 32768:
            status.set_text("Select a model and enter a prompt of up to 32,768 characters.")
            return

        def results(value):
            answer.get_buffer().set_text(value.get("response", ""))
            status.set_text("Response ready. Ollama was asked to release the model.")
        work(lambda: request("/api/generate", {"model": model, "prompt": query, "stream": False,
                     "keep_alive": 0, "options": {"num_predict": 512}}), results)

    refresh_button = button("_Refresh local models", refresh)
    send = button("_Generate locally", generate)
    send.set_sensitive(False)
    box.add(status)
    box.add(refresh_button)
    box.add(models)
    for label, editor in (("Prompt", prompt), ("Response", answer)):
        box.add(text(label))
        section = Gtk.ScrolledWindow(min_content_height=85)
        section.add(editor)
        box.pack_start(section, True, True, 0)
    box.add(send)
    box.add(button("_Copy response", lambda _: copy(answer.get_buffer().get_text(
        *answer.get_buffer().get_bounds(), True), status)))
