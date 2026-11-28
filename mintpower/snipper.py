"""Visual X11 screen selection and a native image review surface."""

from pathlib import Path
import tempfile

import gi
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk

from .tools import button, text
from .controls import icon_button, menu_button


def bounds(first, last, width, height):
    left, right = sorted((round(first[0]), round(last[0])))
    top, bottom = sorted((round(first[1]), round(last[1])))
    left, top = max(0, left), max(0, top)
    right, bottom = min(width, right), min(height, bottom)
    if right - left < 2 or bottom - top < 2:
        return None
    return left, top, right - left, bottom - top


def freeform_crop(image, points):
    import cairo

    first = min(x for x, _ in points), min(y for _, y in points)
    last = max(x for x, _ in points), max(y for _, y in points)
    area = bounds(first, last, image.get_width(), image.get_height())
    if area is None:
        return None
    left, top, width, height = area
    canvas = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    context = cairo.Context(canvas)
    context.move_to(points[0][0] - left, points[0][1] - top)
    for x, y in points[1:]:
        context.line_to(x - left, y - top)
    context.close_path()
    context.clip()
    Gdk.cairo_set_source_pixbuf(context, image, -left, -top)
    context.paint()
    return Gdk.pixbuf_get_from_surface(canvas, 0, 0, width, height)


def open_snipper(app, studio=False):
    for existing in app.get_windows():
        if existing.get_title() == "MintPower Capture":
            existing.present()
            return
    gi.require_foreign("cairo")
    import cairo

    screen = Gdk.Screen.get_default()
    root = screen.get_root_window()
    if root is None:
        raise ValueError("The visual snipper requires an X11 screen.")
    display = root.get_display()
    _, pointer_x, pointer_y = display.get_default_seat().get_pointer().get_position()
    monitor = display.get_monitor_at_point(pointer_x, pointer_y)
    geometry = monitor.get_geometry()
    desktop = Gdk.pixbuf_get_from_window(root, 0, 0, root.get_width(), root.get_height())
    if desktop is None:
        raise ValueError("Cinnamon did not provide a desktop image.")
    image = desktop.new_subpixbuf(geometry.x, geometry.y, geometry.width, geometry.height)
    windows = []
    for item in reversed(screen.get_window_stack() or []):
        try:
            _, x, y = item.get_origin()
            width, height = item.get_width(), item.get_height()
            if width > 20 and height > 20:
                windows.append((x, y, width, height))
        except (TypeError, GLib.Error):
            continue

    overlay = Gtk.ApplicationWindow(application=app, decorated=False, title="MintPower Capture")
    overlay.get_style_context().add_class("mintpower")
    overlay.set_default_size(geometry.width, geometry.height)
    provider = Gtk.CssProvider()
    provider.load_from_path(str(Path(__file__).with_name("style.css")))
    Gtk.StyleContext.add_provider_for_screen(screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    overlay.set_skip_taskbar_hint(True)
    overlay.set_keep_above(True)
    overlay.set_modal(True)
    overlay.fullscreen_on_monitor(screen, next(index for index in range(display.get_n_monitors())
                                               if display.get_monitor(index) == monitor))
    layout = Gtk.Overlay()
    canvas = Gtk.DrawingArea()
    canvas.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK |
                      Gdk.EventMask.POINTER_MOTION_MASK)
    layout.add(canvas)
    overlay.add(layout)
    toolbar = Gtk.Box(spacing=5, margin_top=20, halign=Gtk.Align.CENTER, valign=Gtk.Align.START)
    toolbar.get_style_context().add_class("snip-toolbar")
    layout.add_overlay(toolbar)
    hint = Gtk.Label(label="Drag to select an area · Esc cancels", margin_bottom=20,
                     halign=Gtk.Align.CENTER, valign=Gtk.Align.END)
    hint.get_style_context().add_class("snip-helper")
    layout.add_overlay(hint)
    layout.set_overlay_pass_through(hint, True)
    mode = "rectangle"
    anchor = None
    position = None
    points = []
    modes = {}

    def selected_window():
        if position is None:
            return None
        x, y = position[0] + geometry.x, position[1] + geometry.y
        for left, top, width, height in windows:
            if left <= x < left + width and top <= y < top + height:
                return left, top, width, height
        return None

    def mark_path(context):
        if mode == "window":
            target = selected_window()
            if target:
                x, y, width, height = target
                context.rectangle(x - geometry.x, y - geometry.y, width, height)
                return True
        elif mode in ("rectangle", "text") and anchor and position:
            x, y = anchor
            x2, y2 = position
            context.rectangle(min(x, x2), min(y, y2), abs(x - x2), abs(y - y2))
            return True
        elif mode == "freeform" and points:
            context.move_to(*points[0])
            for point in points[1:]:
                context.line_to(*point)
            context.close_path()
            return True
        return False

    def draw(_, context):
        Gdk.cairo_set_source_pixbuf(context, image, 0, 0)
        context.paint()
        context.set_source_rgba(.018, .04, .07, .55)
        context.paint()
        if mark_path(context):
            context.save()
            context.clip_preserve()
            Gdk.cairo_set_source_pixbuf(context, image, 0, 0)
            context.paint()
            context.restore()
            context.set_source_rgb(.3, .9, .76)
            context.set_line_width(2)
            context.stroke()
        elif position:
            x, y = position
            context.set_source_rgba(.8, 1, .95, .7)
            context.set_line_width(1)
            context.move_to(x - 13, y)
            context.line_to(x + 13, y)
            context.move_to(x, y - 13)
            context.line_to(x, y + 13)
            context.stroke()
        return False

    def finish(result, toast_anchor=None):
        if result is None:
            return
        from .capture_output import quick_capture

        use_ocr = mode == "text"
        open_editor = studio_button.get_active() and not use_ocr

        def after_capture():
            if open_editor:
                review(app, result, copy_on_open=False)

        # Start the output transaction before dismissing the only window.
        app.hold()
        overlay.destroy()
        try:
            quick_capture(app, result, use_ocr, after_capture, anchor=toast_anchor)
        finally:
            app.release()

    updating_modes = False

    def select(value):
        nonlocal mode, anchor, points, updating_modes
        if updating_modes:
            return
        mode, anchor, points = value, None, []
        updating_modes = True
        try:
            for name, control in modes.items():
                control.set_active(name == value)
        finally:
            updating_modes = False
        hint.set_text({"rectangle": "Drag to save and copy · Esc cancels",
                       "freeform": "Draw a closed outline · Esc cancels",
                       "window": "Click a highlighted window · Esc cancels",
                       "text": "Drag around text to copy it · Esc cancels"}[value])
        canvas.queue_draw()

    for value, label, icon in (
        ("rectangle", "Rectangle", "edit-select-all-symbolic"),
        ("freeform", "Freeform", "draw-freehand-symbolic"),
        ("window", "Window", "view-restore-symbolic"),
        ("text", "OCR Text", "edit-find-symbolic"),
    ):
        mode_button = icon_button(label, icon, lambda _, key=value: select(key), True)
        modes[value] = mode_button
        toolbar.add(mode_button)
    toolbar.add(icon_button("Full screen", "view-fullscreen-symbolic", lambda _: finish(desktop)))

    def recording(_):
        launcher = str(Path(__file__).resolve().parents[1] / "mintpower-launch")
        try:
            Gio.Subprocess.new([launcher, "recording"], Gio.SubprocessFlags.NONE)
            overlay.destroy()
        except GLib.Error as error:
            hint.set_text(error.message)

    toolbar.add(icon_button("Record", "media-record-symbolic", recording))
    studio_button = icon_button("Studio", "document-edit-symbolic", lambda _: None, True)
    studio_button.set_active(studio)
    studio_button.set_tooltip_text("Open the captured image in Studio")
    toolbar.add(studio_button)
    toolbar.add(icon_button("Cancel", "window-close-symbolic", lambda _: overlay.destroy()))
    select("rectangle")

    def motion(_, event):
        nonlocal position
        position = event.x, event.y
        if anchor and mode == "freeform" and len(points) < 4096:
            points.append(position)
        if anchor and mode in ("rectangle", "text"):
            area = bounds(anchor, position, geometry.width, geometry.height)
            if area:
                hint.set_text(f"{area[2]} × {area[3]} px · Release to capture")
        canvas.queue_draw()
        return True

    def press(_, event):
        nonlocal anchor, position, points
        if event.button == 1:
            position = event.x, event.y
            anchor = position
            points = [position]
        return True

    def release(_, event):
        nonlocal anchor, position, points
        if event.button != 1 or anchor is None:
            return True
        position = event.x, event.y
        if mode == "freeform":
            finish(freeform_crop(image, [*points, position]))
        elif mode == "window":
            target = selected_window()
            if target:
                left, top, width, height = target
                crop = bounds((left, top), (left + width, top + height), desktop.get_width(), desktop.get_height())
                if crop:
                    finish(desktop.new_subpixbuf(*crop).copy())
        else:
            crop = bounds(anchor, position, geometry.width, geometry.height)
            if crop:
                finish(image.new_subpixbuf(*crop).copy(),
                       (geometry.x + crop[0], geometry.y + crop[1] + crop[3]))
        anchor, points = None, []
        return True

    def key(_, event):
        modes_by_key = {Gdk.KEY_r: "rectangle", Gdk.KEY_f: "freeform", Gdk.KEY_w: "window", Gdk.KEY_t: "text"}
        if event.keyval == Gdk.KEY_Escape:
            overlay.destroy()
        elif event.keyval in modes_by_key:
            select(modes_by_key[event.keyval])
        elif event.keyval == Gdk.KEY_a:
            finish(desktop)
        else:
            return False
        return True

    canvas.connect("draw", draw)
    canvas.connect("motion-notify-event", motion)
    canvas.connect("button-press-event", press)
    canvas.connect("button-release-event", release)
    overlay.connect("key-press-event", key)
    overlay.show_all()
    cursor = Gdk.Cursor.new_from_name(display, "crosshair")
    canvas.get_window().set_cursor(cursor)
    overlay.present()


def review(app, source, copy_on_open=True):
    import cairo
    from .desktop import run
    from .history import remember
    from .ocr import ocr_args

    window = Gtk.ApplicationWindow(application=app, title="Screen Studio · Capture Review")
    window.set_default_size(850, 625)
    window.get_style_context().add_class("mintpower")
    header = Gtk.HeaderBar(title="Screen Studio", subtitle=f"{source.get_width()} × {source.get_height()} px",
                           show_close_button=True)
    window.set_titlebar(header)
    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=12)
    window.add(body)
    actions = Gtk.Box(spacing=5)
    actions.get_style_context().add_class("snip-review-toolbar")
    body.add(actions)
    canvas = Gtk.DrawingArea()
    canvas.get_style_context().add_class("snip-review")
    canvas.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.POINTER_MOTION_MASK |
                      Gdk.EventMask.BUTTON_RELEASE_MASK)
    body.pack_start(canvas, True, True, 0)
    text_panel = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_UP)
    text_panel.get_style_context().add_class("snip-text-panel")
    text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=8)
    text_bar = Gtk.Box(spacing=8)
    text_heading = text("Recognised text")
    text_heading.get_style_context().add_class("module-title")
    text_bar.pack_start(text_heading, True, True, 0)
    text_box.add(text_bar)
    text_content = Gtk.TextView(editable=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
    text_content.get_accessible().set_name("Recognised text")
    text_scroll = Gtk.ScrolledWindow(min_content_height=120)
    text_scroll.add(text_content)
    text_box.add(text_scroll)
    text_panel.add(text_box)
    body.pack_start(text_panel, False, False, 0)
    status = text("Capture copied. Select OCR Text to recognise text in this image.")
    body.pack_end(status, False, False, 0)
    strokes, undone = [], []
    active = None
    tool = "pen"
    annotation_text = ""
    clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    recognizing = False

    def copy_extracted(control):
        buffer = text_content.get_buffer()
        value = buffer.get_text(*buffer.get_bounds(), True)
        if value.strip():
            clipboard.set_text(value, -1)
            clipboard.store()
            status.set_text("Recognised text copied.")
            from . import toast
            toast.show("Text copied", toast.widget_anchor(control), app)

    copy_text = icon_button("Copy text", "edit-copy-symbolic", copy_extracted)
    copy_text.set_sensitive(False)
    text_bar.add(copy_text)
    text_bar.add(icon_button("Close text", "window-close-symbolic",
                             lambda _: text_panel.set_reveal_child(False)))

    def paint(context):
        Gdk.cairo_set_source_pixbuf(context, source, 0, 0)
        context.paint()
        for kind, points, value in strokes:
            first, last = points[0], points[-1]
            x, y = first
            x2, y2 = last
            context.set_source_rgba(*((.99, .82, .18, .45) if kind == "highlight" else (.99, .22, .31, 1)))
            context.set_line_width(19 if kind == "highlight" else 3)
            context.set_line_cap(cairo.LINE_CAP_ROUND)
            context.set_line_join(cairo.LINE_JOIN_ROUND)
            if kind == "label":
                context.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
                context.set_font_size(22)
                context.move_to(x, y)
                context.show_text(value)
                context.new_path()
            elif kind == "rectangle":
                context.rectangle(min(x, x2), min(y, y2), abs(x2 - x), abs(y2 - y))
            elif kind == "arrow":
                import math
                direction = math.atan2(y2 - y, x2 - x)
                context.move_to(x, y)
                context.line_to(x2, y2)
                for wing in (-.55, .55):
                    context.move_to(x2, y2)
                    context.line_to(x2 - 16 * math.cos(direction + wing), y2 - 16 * math.sin(direction + wing))
            elif kind in ("pixelate", "blur"):
                region = bounds(first, last, source.get_width(), source.get_height())
                if region:
                    left, top, width, height = region
                    crop = source.new_subpixbuf(*region)
                    reduced = crop.scale_simple(max(1, width // 12), max(1, height // 12),
                                                GdkPixbuf.InterpType.BILINEAR)
                    interpolation = GdkPixbuf.InterpType.NEAREST if kind == "pixelate" else GdkPixbuf.InterpType.BILINEAR
                    enlarged = reduced.scale_simple(width, height, interpolation)
                    Gdk.cairo_set_source_pixbuf(context, enlarged, left, top)
                    context.rectangle(left, top, width, height)
                    context.fill()
            elif kind == "eraser":
                context.save()
                Gdk.cairo_set_source_pixbuf(context, source, 0, 0)
                context.set_line_width(22)
                context.move_to(x, y)
                for point in points[1:]:
                    context.line_to(*point)
                if len(points) == 1:
                    context.line_to(x + .01, y)
                context.stroke()
                context.restore()
            else:
                context.move_to(x, y)
                for point in points[1:]:
                    context.line_to(*point)
                if len(points) == 1:
                    context.line_to(x + .01, y)
            context.stroke()

    def metrics():
        width, height = canvas.get_allocated_width(), canvas.get_allocated_height()
        scale = min(1, width / source.get_width(), height / source.get_height())
        return (width - source.get_width() * scale) / 2, (height - source.get_height() * scale) / 2, scale

    def draw(_, context):
        context.set_source_rgb(.12, .15, .18)
        context.paint()
        x, y, scale = metrics()
        context.translate(x, y)
        context.scale(scale, scale)
        context.rectangle(0, 0, source.get_width(), source.get_height())
        context.clip()
        paint(context)
        if tool == "crop" and active:
            x, y = active[0]
            x2, y2 = active[-1]
            context.rectangle(min(x, x2), min(y, y2), abs(x - x2), abs(y - y2))
            context.set_source_rgba(.2, .9, .72, .25)
            context.fill_preserve()
            context.set_source_rgb(.2, .9, .72)
            context.set_line_width(2)
            context.stroke()
        return False

    def point(event):
        x, y, scale = metrics()
        if scale <= 0:
            return None
        x, y = (event.x - x) / scale, (event.y - y) / scale
        if 0 <= x < source.get_width() and 0 <= y < source.get_height():
            return x, y
        return None

    def start(_, event):
        nonlocal active
        hit = point(event)
        if event.button == 1 and hit is not None and len(strokes) < 100:
            active = [hit]
            if tool != "crop":
                strokes.append((tool, active, annotation_text if tool == "label" else ""))
                undone.clear()
            canvas.queue_draw()
        return True

    def drag(_, event):
        hit = point(event)
        if active is not None and hit is not None and len(active) < 4096:
            active.append(hit)
            canvas.queue_draw()
        return True

    def end(_, event):
        nonlocal active, source
        hit = point(event)
        if tool == "crop" and active and hit:
            area = bounds(active[0], hit, source.get_width(), source.get_height())
            if area:
                source = image().new_subpixbuf(*area).copy()
                strokes.clear()
                undone.clear()
                header.set_subtitle(f"{area[2]} × {area[3]} px")
                status.set_text("Image cropped. Previous marks were applied.")
        active = None
        canvas.queue_draw()
        return True

    def image():
        if not strokes:
            return source
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, source.get_width(), source.get_height())
        paint(cairo.Context(surface))
        return Gdk.pixbuf_get_from_surface(surface, 0, 0, source.get_width(), source.get_height())

    def copy_image(_):
        clipboard.set_image(image())
        clipboard.store()
        status.set_text("Image copied to the clipboard.")

    def save_image(_):
        choice = Gtk.FileChooserDialog(title="Save capture", transient_for=window, action=Gtk.FileChooserAction.SAVE)
        choice.add_buttons("_Cancel", Gtk.ResponseType.CANCEL, "_Save", Gtk.ResponseType.OK)
        choice.set_current_name("Screenshot.png")
        choice.set_do_overwrite_confirmation(True)
        try:
            if choice.run() == Gtk.ResponseType.OK:
                filename = choice.get_filename()
                image().savev(filename, "png", [], [])
                remember("screenshots", filename)
                status.set_text(f"Saved {Path(filename).name}.")
        except (OSError, GLib.Error) as error:
            status.set_text(str(error))
        finally:
            choice.destroy()

    def ocr(_):
        nonlocal recognizing
        if recognizing:
            text_panel.set_reveal_child(True)
            return
        buffer = text_content.get_buffer()
        buffer.set_text("")
        copy_text.set_sensitive(False)
        text_panel.set_reveal_child(True)
        temp = tempfile.TemporaryDirectory(prefix="mintpower-snip-ocr-")
        filename = Path(temp.name) / "capture.png"
        args = ocr_args(filename)
        if not args:
            temp.cleanup()
            buffer.set_text("The local OCR engine or English language data could not be found.")
            return
        try:
            source.savev(str(filename), "png", [], [])
        except GLib.Error as error:
            temp.cleanup()
            buffer.set_text(error.message)
            return
        recognizing = True
        text_heading.set_text("Recognising text locally…")
        status.set_text("Recognising text from the capture…")

        def complete(ok, result):
            nonlocal recognizing
            temp.cleanup()
            recognizing = False
            if not window.get_application():
                return
            text_heading.set_text("Recognised text")
            if not ok or not result.strip():
                buffer.set_text(result if not ok and result else "No text recognised in this capture.")
                status.set_text("Text recognition finished.")
                return
            buffer.set_text(result)
            copy_text.set_sensitive(True)
            status.set_text("Text ready. Select a passage or use Copy text.")

        run(args, complete)

    def choose_tool(value):
        nonlocal tool
        tool = value
        status.set_text(f"{value.capitalize()} selected. Draw on the image.")

    def label_tool(_):
        nonlocal annotation_text, tool
        dialog = Gtk.Dialog(title="Add text", transient_for=window, modal=True)
        dialog.add_buttons("_Cancel", Gtk.ResponseType.CANCEL, "_Place text", Gtk.ResponseType.OK)
        entry = Gtk.Entry(max_length=160, placeholder_text="Enter annotation text", margin=12)
        dialog.get_content_area().add(entry)
        dialog.show_all()
        if dialog.run() == Gtk.ResponseType.OK and entry.get_text().strip():
            annotation_text = entry.get_text().strip()
            tool = "label"
            status.set_text("Click the image to place the text.")
        dialog.destroy()

    def resize(_):
        nonlocal source
        dialog = Gtk.Dialog(title="Resize capture", transient_for=window, modal=True)
        dialog.add_buttons("_Cancel", Gtk.ResponseType.CANCEL, "_Resize", Gtk.ResponseType.OK)
        width = Gtk.SpinButton.new_with_range(32, min(8192, source.get_width() * 2), 1)
        width.set_value(source.get_width())
        controls = Gtk.Box(spacing=8, margin=12)
        controls.add(text("Width in pixels"))
        controls.add(width)
        dialog.get_content_area().add(controls)
        dialog.show_all()
        if dialog.run() == Gtk.ResponseType.OK:
            original = image()
            result_width = width.get_value_as_int()
            result_height = round(result_width * original.get_height() / original.get_width())
            if result_height <= 8192 and result_width * result_height <= 32000000:
                source = original.scale_simple(result_width, result_height, GdkPixbuf.InterpType.BILINEAR)
                strokes.clear()
                undone.clear()
                header.set_subtitle(f"{result_width} × {result_height} px")
                canvas.queue_draw()
                status.set_text("Image resized. Previous marks were applied.")
            else:
                status.set_text("Requested output is too large.")
        dialog.destroy()

    def swap(first, second):
        if first:
            second.append(first.pop())
            canvas.queue_draw()

    for label, icon, callback in (
        ("Pen", "document-edit-symbolic", lambda _: choose_tool("pen")),
        ("Highlight", "color-select-symbolic", lambda _: choose_tool("highlight")),
        ("Undo", "edit-undo-symbolic", lambda _: swap(strokes, undone)),
        ("Redo", "edit-redo-symbolic", lambda _: swap(undone, strokes)),
        ("Copy", "edit-copy-symbolic", copy_image),
        ("OCR Text", "edit-find-symbolic", ocr),
        ("Save", "document-save-symbolic", save_image),
    ):
        actions.add(icon_button(label, icon, callback))
    items = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin=7)
    more = menu_button("Edit tools", "emblem-system-symbolic", items)
    palette = more.get_popover()

    def edit(callback):
        def selected(control):
            palette.popdown()
            callback(control)
        return selected

    for name, icon, callback in (
        ("Arrow", "go-next-symbolic", lambda _: choose_tool("arrow")),
        ("Rectangle", "view-grid-symbolic", lambda _: choose_tool("rectangle")),
        ("Text annotation", "insert-text-symbolic", label_tool),
        ("Blur", "image-filter-symbolic", lambda _: choose_tool("blur")),
        ("Pixelate", "view-grid-symbolic", lambda _: choose_tool("pixelate")),
        ("Crop", "edit-cut-symbolic", lambda _: choose_tool("crop")),
        ("Eraser", "edit-clear-symbolic", lambda _: choose_tool("eraser")),
        ("Resize", "zoom-fit-best-symbolic", resize),
    ):
        items.add(icon_button(name, icon, edit(callback), labelled=True))
    items.show_all()
    actions.pack_end(more, False, False, 0)
    canvas.connect("draw", draw)
    canvas.connect("button-press-event", start)
    canvas.connect("motion-notify-event", drag)
    canvas.connect("button-release-event", end)
    window.connect("key-press-event", lambda _, event: window.close() or True if event.keyval == Gdk.KEY_Escape else False)
    if copy_on_open:
        clipboard.set_image(source)
        clipboard.store()
    window.show_all()
    window.present()
