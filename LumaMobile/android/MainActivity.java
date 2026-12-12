package local.luma.photo;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.util.Base64;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.Toast;
import java.io.File;
import java.io.IOException;
import java.io.OutputStream;
import java.io.RandomAccessFile;
import java.net.URLConnection;
import java.util.Collections;

public final class MainActivity extends Activity {
    private static final String ORIGIN = "https://appassets.androidplatform.net/";
    private static final int OPEN = 8, SAVE = 9;
    private final ExportBridge bridge = new ExportBridge();
    private WebView browser;
    private ComputerLink link;
    private ValueCallback<Uri[]> importing;
    private RandomAccessFile pendingExport;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(0xff090909);
        if (Build.VERSION.SDK_INT >= 30) {
            getWindow().setDecorFitsSystemWindows(false);
            root.setOnApplyWindowInsetsListener((view, insets) -> {
                Insets area = insets.getInsets(WindowInsets.Type.systemBars()
                        | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                view.setPadding(area.left, area.top, area.right, area.bottom);
                return WindowInsets.CONSUMED;
            });
        }
        browser = new WebView(this);
        browser.setBackgroundColor(0xff090909);
        WebSettings settings = browser.getSettings();
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setBlockNetworkLoads(true);
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setTextZoom(100);
        browser.setWebViewClient(new LocalClient());
        browser.setWebChromeClient(new WebChromeClient() {
            @Override public boolean onShowFileChooser(WebView view,
                    ValueCallback<Uri[]> callback, FileChooserParams params) {
                if (importing != null) importing.onReceiveValue(null);
                importing = callback;
                boolean recipe = false;
                for (String type : params.getAcceptTypes()) if ("application/json".equals(type)||".json".equals(type)) recipe = true;
                Intent pick = new Intent(Intent.ACTION_OPEN_DOCUMENT)
                        .addCategory(Intent.CATEGORY_OPENABLE)
                        .setType(recipe ? "application/json" : "image/*")
                        .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, params.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE)
                        .putExtra(Intent.EXTRA_LOCAL_ONLY, true)
                        .putExtra(Intent.EXTRA_MIME_TYPES,
                                recipe ? new String[]{"application/json"} : new String[]{"image/jpeg", "image/png", "image/webp"});
                try {
                    startActivityForResult(pick, OPEN);
                } catch (RuntimeException failure) {
                    importing = null;
                    callback.onReceiveValue(null);
                    Toast.makeText(MainActivity.this, "无法启动系统文件选择器", Toast.LENGTH_SHORT).show();
                }
                return true;
            }
        });
        browser.addJavascriptInterface(bridge, "PrismNative");
        link=new ComputerLink(this,browser);
        browser.addJavascriptInterface(link,"LumaComputer");
        root.addView(browser, new FrameLayout.LayoutParams(-1, -1));
        setContentView(root);
        browser.loadUrl(ORIGIN + "index.html");
        if (Build.VERSION.SDK_INT >= 33) {
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(0, this::handleBack);
        }
    }

    private final class LocalClient extends WebViewClient {
        @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
            return true; // The editor is a single document.
        }

        @Override public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
            String url = request.getUrl().toString();
            if (url.startsWith(ORIGIN) && "GET".equals(request.getMethod())) {
                String path = url.substring(ORIGIN.length());
                if (path.matches("[A-Za-z0-9_.@/-]+") && !path.contains("..") && !path.startsWith("/")) {
                    String type = URLConnection.guessContentTypeFromName(path);
                    if (path.endsWith(".html")) type = "text/html";
                    if (path.endsWith(".js")) type = "application/javascript";
                    if (path.endsWith(".css")) type = "text/css";
                    if (path.endsWith(".svg")) type = "image/svg+xml";
                    if (path.endsWith(".wasm")) type = "application/wasm";
                    if (path.endsWith(".task") || path.endsWith(".tflite")) type = "application/octet-stream";
                    if (type == null) type = "application/octet-stream";
                    try {
                        return new WebResourceResponse(type, "UTF-8", 200, "OK",
                                Collections.singletonMap("Cache-Control", "no-store"), getAssets().open(path));
                    } catch (IOException missing) { /* fall through */ }
                }
            }
            return new WebResourceResponse("text/plain", "UTF-8", 404, "Not Found", null, null);
        }
    }

    // Calls run serially on WebView's JS interface thread. Unlink the open
    // file immediately so cancellation or process death leaves no photo.
    public final class ExportBridge {
        private RandomAccessFile output;

        @JavascriptInterface public synchronized void send(String message) {
            if (message == null) return;
            try {
                if ("abort".equals(message)) { release(); return; }
                if (message.startsWith("begin:")) {
                    release();
                    String ext = message.substring(6);
                    if (!ext.matches("jpg|png|webp|json|zip")) throw new IOException();
                    format = ext;
                    File tmp = File.createTempFile("photo-", ".tmp", getCacheDir());
                    output = new RandomAccessFile(tmp, "rw");
                    if (!tmp.delete()) throw new IOException();
                } else if (output != null && message.startsWith("data:")) {
                    if (message.length() > 600000) throw new IOException();
                    byte[] chunk = Base64.decode(message.substring(5), Base64.NO_WRAP);
                    if (output.length() + chunk.length > 2048L * 1024 * 1024) throw new IOException();
                    output.write(chunk);
                } else if (output != null && "finish".equals(message)) {
                    if (output.length() == 0) throw new IOException();
                    output.seek(0);
                    RandomAccessFile ready = output;
                    String ext = format;
                    output = null;
                    runOnUiThread(() -> chooseDestination(ready, ext));
                }
            } catch (IOException | RuntimeException failure) {
                release();
                runOnUiThread(() -> notifyPage("error"));
            }
        }
        private String format;
        synchronized void release() {
            discard(output);
            output = null;
        }
    }

    private static void discard(RandomAccessFile file) {
        if (file != null) try { file.close(); } catch (IOException ignored) {}
    }

    private void chooseDestination(RandomAccessFile source, String ext) {
        if (browser == null || isFinishing() || pendingExport != null) {
            discard(source);
            return;
        }
        pendingExport = source;
        Intent save = new Intent(Intent.ACTION_CREATE_DOCUMENT)
                .addCategory(Intent.CATEGORY_OPENABLE)
                .setType("json".equals(ext) ? "application/json" : "zip".equals(ext) ? "application/zip" : "image/" + ("jpg".equals(ext) ? "jpeg" : ext))
                .putExtra(Intent.EXTRA_LOCAL_ONLY, true)
                .putExtra(Intent.EXTRA_TITLE, "拾光-" + System.currentTimeMillis() + "." + ext);
        try {
            startActivityForResult(save, SAVE);
        } catch (RuntimeException failure) {
            discard(pendingExport);
            pendingExport = null;
            notifyPage("error");
        }
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (link!=null && link.scanResult(request,result,data)) return;
        Uri uri = result == RESULT_OK && data != null ? data.getData() : null;
        boolean valid = uri != null && "content".equals(uri.getScheme());
        if (request == OPEN && importing != null) {
            android.content.ClipData clip = result == RESULT_OK && data != null ? data.getClipData() : null;
            if (clip != null && clip.getItemCount() > 0) {
                java.util.ArrayList<Uri> items = new java.util.ArrayList<>();
                for (int i = 0; i < clip.getItemCount(); i++) {
                    Uri item = clip.getItemAt(i).getUri();
                    if(item != null && "content".equals(item.getScheme())) items.add(item);
                }
                importing.onReceiveValue(items.isEmpty()?null:items.toArray(new Uri[0]));
            } else importing.onReceiveValue(valid ? new Uri[]{uri} : null);
            importing = null;
        } else if (request == SAVE && pendingExport != null) {
            RandomAccessFile source = pendingExport;
            pendingExport = null;
            if (!valid) {
                discard(source);
                notifyPage(result == RESULT_CANCELED ? "cancel" : "error");
                return;
            }
            new Thread(() -> copyPhoto(source, uri), "PrismExport").start();
        }
    }

    private void copyPhoto(RandomAccessFile source, Uri uri) {
        try (RandomAccessFile input = source;
             OutputStream out = getContentResolver().openOutputStream(uri, "w")) {
            if (out == null) throw new IOException();
            byte[] buffer = new byte[64 * 1024];
            int count;
            while ((count = input.read(buffer)) != -1) out.write(buffer, 0, count);
        } catch (IOException | RuntimeException failure) {
            runOnUiThread(() -> notifyPage("error"));
            return;
        }
        runOnUiThread(() -> notifyPage("ok"));
    }

    private void notifyPage(String status) {
        if (browser != null) browser.evaluateJavascript("window.saved('" + status + "')", null);
    }

    private void handleBack() {
        if (browser != null) browser.evaluateJavascript(
                "typeof window.back === 'function' && window.back()",
                consumed -> { if (!"true".equals(consumed)) finish(); });
    }

    @Override public void onBackPressed() { handleBack(); }

    @Override protected void onPause() {
        if (browser != null) browser.evaluateJavascript("if(typeof Projects!=='undefined')Projects.flush()",null);
        super.onPause();
    }

    @Override protected void onDestroy() {
        if (importing != null) importing.onReceiveValue(null);
        discard(pendingExport);
        bridge.release();
        ((ViewGroup)browser.getParent()).removeView(browser);
        browser.removeJavascriptInterface("PrismNative");
        browser.removeJavascriptInterface("LumaComputer");
        if(link!=null)link.close();
        browser.destroy();
        browser = null;
        super.onDestroy();
    }
}

