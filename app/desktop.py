"""HeroUI desktop launcher; browser mode uses the same local adapter."""
import argparse
import threading
import time
from app.desktop_api import DesktopState, DesktopServer


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--browser', action='store_true')
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--no-open', action='store_true')
    parser.add_argument('--page', choices=('batch',), default=None)
    options = parser.parse_args(argv)
    state = DesktopState()
    state.start_page = options.page
    server = DesktopServer(state, options.port)
    if not (server.static_root / 'index.html').is_file():
        raise SystemExit('请先在 frontend 目录执行 npm install 和 npm run build。')
    if options.browser:
        print(server.url, flush=True)
        if not options.no_open:
            import webbrowser
            webbrowser.open(server.url)
        try:
            server.serve_forever()
        finally:
            state.cancel_event.set()
            server.server_close()
        return
    import webview
    import sys
    if getattr(sys,'frozen',False):
        from app.portable_runtime import resource_dir
        webview.settings['WEBVIEW2_RUNTIME_PATH'] = str(resource_dir()/'runtime/WebView2')
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    state.window = webview.create_window('ProMS PASS', server.url, width=1440, height=940,
                                       min_size=(1040, 720), background_color='#ffffff', text_select=True)
    close_pending = threading.Event()
    close_ready = threading.Event()

    def finish_then_close():
        try:
            while state.job and state.job['status'] == 'running':
                time.sleep(.1)
            deadline = time.monotonic() + 12
            result = 'failed'
            try:
                while time.monotonic() < deadline:
                    result = state.window.evaluate_js(
                        "window.promsDraftClose ? window.promsDraftClose() : 'saved'"
                    )
                    if result in ('saved', 'failed'):
                        break
                    time.sleep(.1)
            except Exception:
                result = 'failed'
            if result == 'saved' or state.window.create_confirmation_dialog(
                    '配置未保存', '未能确认草稿已保存。是否仍要退出？'):
                close_ready.set()
                state.window.destroy()
        finally:
            close_pending.clear()

    def closing():
        if close_ready.is_set():
            return True
        if close_pending.is_set():
            return False
        close_pending.set()
        if state.job and state.job['status'] == 'running':
            if not state.window.create_confirmation_dialog('分析仍在运行', '关闭窗口会取消当前任务，是否关闭？'):
                close_pending.clear()
                return False
            state.cancel_event.set()
        threading.Thread(target=finish_then_close, daemon=True).start()
        return False
    def closed():
        state.cancel_event.set()
        server.shutdown()
    state.window.events.closing += closing
    state.window.events.closed += closed
    try:
        if getattr(sys,'frozen',False):
            from app.portable_runtime import data_dir
            webview.start(gui='edgechromium',storage_path=str(data_dir()/'webview'))
        else:
            webview.start(gui='edgechromium')
    finally:
        server.server_close()


def launch(argv=None):
    try:
        main(argv)
    except Exception as error:
        import traceback
        from datetime import datetime
        from pathlib import Path
        from app.proteomics import PROJECT_DIR
        import sys
        from app.portable_runtime import data_dir
        folder = (data_dir() if getattr(sys,'frozen',False) else PROJECT_DIR) / 'logs'
        folder.mkdir(parents=True, exist_ok=True)
        log = folder / ('desktop-startup-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '.txt')
        log.write_text(traceback.format_exc(), encoding='utf-8')
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, str(error)+'\n\n详情已保存：\n'+str(log), 'ProMS PASS 启动失败', 0x10)
        raise SystemExit(1)


if __name__ == '__main__':
    launch()
