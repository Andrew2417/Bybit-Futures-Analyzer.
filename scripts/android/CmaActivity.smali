.class public Lcom/cma/analyzer/CmaActivity;
.super Landroid/app/Activity;

# Тонкий Android-клиент CMA: WebView с веб-пультом Backend,
# экран первичной настройки адреса сервера и JS-мост window.CMA.

.field private webView:Landroid/webkit/WebView;
.field private prefs:Landroid/content/SharedPreferences;
.field private backPressedAt:J

.method public constructor <init>()V
    .registers 2
    invoke-direct {p0}, Landroid/app/Activity;-><init>()V
    return-void
.end method

# ---------------- настройки (SharedPreferences) ----------------

.method public static prefsAccessor(Lcom/cma/analyzer/CmaActivity;)Landroid/content/SharedPreferences;
    .registers 4
    const-string v0, "cma_settings"
    const/4 v1, 0x0
    invoke-virtual {p0, v0, v1}, Landroid/app/Activity;->getSharedPreferences(Ljava/lang/String;I)Landroid/content/SharedPreferences;
    move-result-object v0
    return-object v0
.end method

.method public static getStoredUrl(Landroid/content/SharedPreferences;)Ljava/lang/String;
    .registers 3
    const-string v0, "server_url"
    const-string v1, ""
    invoke-interface {p0, v0, v1}, Landroid/content/SharedPreferences;->getString(Ljava/lang/String;Ljava/lang/String;)Ljava/lang/String;
    move-result-object v0
    return-object v0
.end method

.method public setServerUrl(Ljava/lang/String;)Ljava/lang/String;
    .registers 8
    if-nez p1, :cond_trim
    const-string v0, "{\"ok\":false,\"error\":\"empty\"}"
    return-object v0
    :cond_trim
    invoke-virtual {p1}, Ljava/lang/String;->trim()Ljava/lang/String;
    move-result-object p1
    const-string v0, "/+$"
    const-string v1, ""
    invoke-virtual {p1, v0, v1}, Ljava/lang/String;->replaceAll(Ljava/lang/String;Ljava/lang/String;)Ljava/lang/String;
    move-result-object p1
    const-string v0, "^https?://[^\\s/]+(:[0-9]+)?$"
    invoke-virtual {p1, v0}, Ljava/lang/String;->matches(Ljava/lang/String;)Z
    move-result v0
    if-nez v0, :cond_save
    const-string v0, "{\"ok\":false,\"error\":\"invalid url\"}"
    return-object v0
    :cond_save
    :try_start_0
    invoke-static {p0}, Lcom/cma/analyzer/CmaActivity;->prefsAccessor(Lcom/cma/analyzer/CmaActivity;)Landroid/content/SharedPreferences;
    move-result-object v0
    invoke-interface {v0}, Landroid/content/SharedPreferences;->edit()Landroid/content/SharedPreferences$Editor;
    move-result-object v0
    const-string v1, "server_url"
    invoke-interface {v0, v1, p1}, Landroid/content/SharedPreferences$Editor;->putString(Ljava/lang/String;Ljava/lang/String;)Landroid/content/SharedPreferences$Editor;
    move-result-object v0
    invoke-interface {v0}, Landroid/content/SharedPreferences$Editor;->apply()V
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0
    :try_start_1
    new-instance v0, Lorg/json/JSONObject;
    invoke-direct {v0}, Lorg/json/JSONObject;-><init>()V
    const-string v1, "ok"
    const/4 v2, 0x1
    invoke-virtual {v0, v1, v2}, Lorg/json/JSONObject;->put(Ljava/lang/String;Z)Lorg/json/JSONObject;
    const-string v1, "value"
    invoke-virtual {v0, v1, p1}, Lorg/json/JSONObject;->put(Ljava/lang/String;Ljava/lang/Object;)Lorg/json/JSONObject;
    invoke-virtual {v0}, Lorg/json/JSONObject;->toString()Ljava/lang/String;
    move-result-object v0
    :try_end_1
    .catch Ljava/lang/Exception; {:try_start_1 .. :try_end_1} :catch_1
    return-object v0
    :catch_0
    move-exception v0
    const-string v0, "{\"ok\":false,\"error\":\"storage\"}"
    return-object v0
    :catch_1
    move-exception v0
    const-string v0, "{\"ok\":false,\"error\":\"json\"}"
    return-object v0
.end method

# ---------------- жизненный цикл ----------------

.method public onCreate(Landroid/os/Bundle;)V
    .registers 8
    invoke-super {p0, p1}, Landroid/app/Activity;->onCreate(Landroid/os/Bundle;)V
    const-string v0, "cma_settings"
    const/4 v1, 0x0
    invoke-virtual {p0, v0, v1}, Landroid/app/Activity;->getSharedPreferences(Ljava/lang/String;I)Landroid/content/SharedPreferences;
    move-result-object v0
    iput-object v0, p0, Lcom/cma/analyzer/CmaActivity;->prefs:Landroid/content/SharedPreferences;
    invoke-virtual {p0}, Lcom/cma/analyzer/CmaActivity;->createChannel()V

    new-instance v0, Landroid/webkit/WebView;
    invoke-direct {v0, p0}, Landroid/webkit/WebView;-><init>(Landroid/content/Context;)V
    iput-object v0, p0, Lcom/cma/analyzer/CmaActivity;->webView:Landroid/webkit/WebView;
    invoke-virtual {p0, v0}, Landroid/app/Activity;->setContentView(Landroid/view/View;)V

    invoke-virtual {v0}, Landroid/webkit/WebView;->getSettings()Landroid/webkit/WebSettings;
    move-result-object v1
    const/4 v2, 0x1
    invoke-virtual {v1, v2}, Landroid/webkit/WebSettings;->setJavaScriptEnabled(Z)V
    invoke-virtual {v1, v2}, Landroid/webkit/WebSettings;->setDomStorageEnabled(Z)V
    invoke-virtual {v1, v2}, Landroid/webkit/WebSettings;->setAllowFileAccess(Z)V
    invoke-virtual {v1, v2}, Landroid/webkit/WebSettings;->setJavaScriptCanOpenWindowsAutomatically(Z)V
    invoke-virtual {v1, v2}, Landroid/webkit/WebSettings;->setSupportZoom(Z)V
    invoke-virtual {v1, v2}, Landroid/webkit/WebSettings;->setBuiltInZoomControls(Z)V
    const-string v2, "UTF-8"
    invoke-virtual {v1, v2}, Landroid/webkit/WebSettings;->setDefaultTextEncodingName(Ljava/lang/String;)V
    const/4 v2, 0x0
    invoke-virtual {v1, v2}, Landroid/webkit/WebSettings;->setDisplayZoomControls(Z)V

    new-instance v1, Lcom/cma/analyzer/CmaActivity$Client;
    invoke-direct {v1, p0}, Lcom/cma/analyzer/CmaActivity$Client;-><init>(Lcom/cma/analyzer/CmaActivity;)V
    invoke-virtual {v0, v1}, Landroid/webkit/WebView;->setWebViewClient(Landroid/webkit/WebViewClient;)V
    new-instance v1, Lcom/cma/analyzer/CmaActivity$Chrome;
    invoke-direct {v1, p0}, Lcom/cma/analyzer/CmaActivity$Chrome;-><init>(Lcom/cma/analyzer/CmaActivity;)V
    invoke-virtual {v0, v1}, Landroid/webkit/WebView;->setWebChromeClient(Landroid/webkit/WebChromeClient;)V

    const-string v1, "CMA"
    new-instance v2, Lcom/cma/analyzer/CmaActivity$Bridge;
    invoke-direct {v2, p0}, Lcom/cma/analyzer/CmaActivity$Bridge;-><init>(Lcom/cma/analyzer/CmaActivity;)V
    invoke-virtual {v0, v2, v1}, Landroid/webkit/WebView;->addJavascriptInterface(Ljava/lang/Object;Ljava/lang/String;)V

    invoke-virtual {p0}, Lcom/cma/analyzer/CmaActivity;->getIntent()Landroid/content/Intent;
    move-result-object v1
    const/4 v2, 0x0
    if-eqz v1, :cond_intent
    const-string v3, "url"
    invoke-virtual {v1, v3}, Landroid/content/Intent;->getStringExtra(Ljava/lang/String;)Ljava/lang/String;
    move-result-object v2
    :cond_intent
    if-eqz v2, :cond_load
    invoke-virtual {p0, v2}, Lcom/cma/analyzer/CmaActivity;->setServerUrl(Ljava/lang/String;)Ljava/lang/String;
    :cond_load
    invoke-virtual {p0}, Lcom/cma/analyzer/CmaActivity;->loadBackend()V

    :try_start_0
    new-instance v1, Landroid/content/Intent;
    const-class v2, Lcom/cma/analyzer/CmaPulseService;
    invoke-direct {v1, p0, v2}, Landroid/content/Intent;-><init>(Landroid/content/Context;Ljava/lang/Class;)V
    invoke-virtual {p0, v1}, Landroid/app/Activity;->startService(Landroid/content/Intent;)Landroid/content/ComponentName;
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0
    return-void
    :catch_0
    move-exception v1
    return-void
.end method

.method public onDestroy()V
    .registers 4
    invoke-super {p0}, Landroid/app/Activity;->onDestroy()V
    :try_start_0
    new-instance v0, Landroid/content/Intent;
    const-class v1, Lcom/cma/analyzer/CmaPulseService;
    invoke-direct {v0, p0, v1}, Landroid/content/Intent;-><init>(Landroid/content/Context;Ljava/lang/Class;)V
    invoke-virtual {p0, v0}, Landroid/app/Activity;->stopService(Landroid/content/Intent;)Z
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0
    return-void
    :catch_0
    move-exception v0
    return-void
.end method

.method public onBackPressed()V
    .registers 7
    invoke-static {}, Ljava/lang/System;->currentTimeMillis()J
    move-result-wide v0
    iget-wide v2, p0, Lcom/cma/analyzer/CmaActivity;->backPressedAt:J
    sub-long/2addr v0, v2
    const-wide/16 v2, 0x7d0
    cmp-long v4, v0, v2
    if-gez v4, :cond_exit
    invoke-static {}, Ljava/lang/System;->currentTimeMillis()J
    move-result-wide v0
    iput-wide v0, p0, Lcom/cma/analyzer/CmaActivity;->backPressedAt:J
    :try_start_0
    const-string v0, "Нажмите ещё раз для выхода"
    const/4 v1, 0x0
    invoke-static {p0, v0, v1}, Landroid/widget/Toast;->makeText(Landroid/content/Context;Ljava/lang/CharSequence;I)Landroid/widget/Toast;
    move-result-object v0
    invoke-virtual {v0}, Landroid/widget/Toast;->show()V
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0
    return-void
    :cond_exit
    invoke-super {p0}, Landroid/app/Activity;->onBackPressed()V
    return-void
    :catch_0
    move-exception v0
    return-void
.end method

# ---------------- канал уведомлений ----------------

.method public createChannel()V
    .registers 8
    :try_start_0
    const-string v0, "channel_cma"
    const-string v1, "CMA Pulse"
    const/4 v2, 0x2
    new-instance v3, Landroid/app/NotificationChannel;
    invoke-direct {v3, v0, v1, v2}, Landroid/app/NotificationChannel;-><init>(Ljava/lang/String;Ljava/lang/CharSequence;I)V
    const-string v1, "Мониторинг связи с CMA Backend"
    invoke-virtual {v3, v1}, Landroid/app/NotificationChannel;->setDescription(Ljava/lang/String;)V
    const-string v1, "notification"
    invoke-virtual {p0, v1}, Landroid/app/Activity;->getSystemService(Ljava/lang/String;)Ljava/lang/Object;
    move-result-object v1
    check-cast v1, Landroid/app/NotificationManager;
    if-nez v1, :cond_create
    return-void
    :cond_create
    invoke-virtual {v1, v3}, Landroid/app/NotificationManager;->createNotificationChannel(Landroid/app/NotificationChannel;)V
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0
    return-void
    :catch_0
    move-exception v0
    return-void
.end method

# ---------------- WebView: Backend или экран настройки ----------------

.method public loadBackend()V
    .registers 8
    invoke-static {p0}, Lcom/cma/analyzer/CmaActivity;->prefsAccessor(Lcom/cma/analyzer/CmaActivity;)Landroid/content/SharedPreferences;
    move-result-object v0
    invoke-static {v0}, Lcom/cma/analyzer/CmaActivity;->getStoredUrl(Landroid/content/SharedPreferences;)Ljava/lang/String;
    move-result-object v0
    if-nez v0, :cond_trim
    invoke-virtual {p0}, Lcom/cma/analyzer/CmaActivity;->loadSetupShell()V
    return-void
    :cond_trim
    const-string v1, "/+$"
    const-string v2, ""
    invoke-virtual {v0, v1, v2}, Ljava/lang/String;->replaceAll(Ljava/lang/String;Ljava/lang/String;)Ljava/lang/String;
    move-result-object v0
    invoke-virtual {v0}, Ljava/lang/String;->length()I
    move-result v1
    if-nez v1, :cond_url
    invoke-virtual {p0}, Lcom/cma/analyzer/CmaActivity;->loadSetupShell()V
    return-void
    :cond_url
    new-instance v1, Ljava/lang/StringBuilder;
    invoke-direct {v1}, Ljava/lang/StringBuilder;-><init>()V
    invoke-virtual {v1, v0}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;
    const-string v2, "/"
    invoke-virtual {v1, v2}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;
    invoke-virtual {v1}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;
    move-result-object v1
    iget-object v2, p0, Lcom/cma/analyzer/CmaActivity;->webView:Landroid/webkit/WebView;
    invoke-virtual {v2, v1}, Landroid/webkit/WebView;->loadUrl(Ljava/lang/String;)V
    return-void
.end method

.method public loadSetupShell()V
    .registers 8
    invoke-static {p0}, Lcom/cma/analyzer/CmaActivity;->prefsAccessor(Lcom/cma/analyzer/CmaActivity;)Landroid/content/SharedPreferences;
    move-result-object v0
    invoke-static {v0}, Lcom/cma/analyzer/CmaActivity;->getStoredUrl(Landroid/content/SharedPreferences;)Ljava/lang/String;
    move-result-object v0
    if-nez v0, :cond_esc
    const-string v0, ""
    :cond_esc
    const-string v1, "'"
    const-string v2, "\\'"
    invoke-virtual {v0, v1, v2}, Ljava/lang/String;->replace(Ljava/lang/CharSequence;Ljava/lang/CharSequence;)Ljava/lang/String;
    move-result-object v0
    const-string v1, "<!DOCTYPE html><html lang='ru'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>CMA</title><style>*{box-sizing:border-box}body{margin:0;background:#0b1220;color:#e5e7eb;font:15px/1.5 system-ui,sans-serif;padding:18px}input,button{font:inherit;padding:11px;border-radius:8px;border:1px solid #334155;background:#111c31;color:#e5e7eb;width:100%}button{background:#0891b2;border:0;font-weight:600;margin-top:12px}h2{color:#22d3ee;margin-top:0}p{color:#94a3b8}.box{max-width:420px;margin:8vh auto;background:#111c31;padding:22px;border-radius:14px;border:1px solid #1e293b}</style></head><body><div class='box'><h2>CMA — подключение</h2><p>Укажите адрес CMA Backend (Ubuntu VPS или сервер в локальной сети), затем нажмите «Подключить».</p><label>URL сервера</label><input id='u' value='"
    const-string v2, "'><button onclick='go()'>Подключить и открыть пульт</button><p id='m'></p></div><script>function go(){var u=document.getElementById('u').value.trim().replace(/\\/+$/,'');if(!/^https?:\\/\\/[^\\s/]+(:[0-9]+)?$/.test(u)){document.getElementById('m').textContent='Некорректный адрес: нужен http://... или https://...';return;}CMA.setServerUrl(u);location.href=u+'/';}</script></body></html>"
    new-instance v3, Ljava/lang/StringBuilder;
    invoke-direct {v3}, Ljava/lang/StringBuilder;-><init>()V
    invoke-virtual {v3, v1}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;
    invoke-virtual {v3, v0}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;
    invoke-virtual {v3, v2}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;
    invoke-virtual {v3}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;
    move-result-object v3
    iget-object v4, p0, Lcom/cma/analyzer/CmaActivity;->webView:Landroid/webkit/WebView;
    const-string v5, "text/html"
    const-string v6, "UTF-8"
    invoke-virtual {v4, v3, v5, v6}, Landroid/webkit/WebView;->loadData(Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;)V
    return-void
.end method
