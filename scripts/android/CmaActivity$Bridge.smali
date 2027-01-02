.class public Lcom/cma/analyzer/CmaActivity$Bridge;
.super Ljava/lang/Object;

# JS-мост CMA: объект window.CMA для веб-пульта в WebView.
# Хранит адрес Backend и JWT-сессию; ключи Bybit остаются на сервере.
# Все методы возвращают JSON-строку: {"ok":true,"value":...} / {"ok":false}.

.field final synthetic this$0:Lcom/cma/analyzer/CmaActivity;

.method public constructor <init>(Lcom/cma/analyzer/CmaActivity;)V
    .registers 2
    iput-object p1, p0, Lcom/cma/analyzer/CmaActivity$Bridge;->this$0:Lcom/cma/analyzer/CmaActivity;
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    return-void
.end method

.method private static result(ZLjava/lang/String;)Ljava/lang/String;
    .registers 5
    :try_start_0
    new-instance v0, Lorg/json/JSONObject;
    invoke-direct {v0}, Lorg/json/JSONObject;-><init>()V
    const-string v1, "ok"
    invoke-virtual {v0, v1, p0}, Lorg/json/JSONObject;->put(Ljava/lang/String;Z)Lorg/json/JSONObject;
    if-nez p1, :cond_skip
    const-string v1, "value"
    invoke-virtual {v0, v1, p1}, Lorg/json/JSONObject;->put(Ljava/lang/String;Ljava/lang/Object;)Lorg/json/JSONObject;
    :cond_skip
    invoke-virtual {v0}, Lorg/json/JSONObject;->toString()Ljava/lang/String;
    move-result-object v0
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0
    return-object v0
    :catch_0
    move-exception v0
    const-string v0, "{\"ok\":false,\"error\":\"json\"}"
    return-object v0
.end method

# ---------------- адрес Backend ----------------

.method public getServerUrl()Ljava/lang/String;
    .registers 4
    :try_start_0
    iget-object v0, p0, Lcom/cma/analyzer/CmaActivity$Bridge;->this$0:Lcom/cma/analyzer/CmaActivity;
    invoke-static {v0}, Lcom/cma/analyzer/CmaActivity;->prefsAccessor(Lcom/cma/analyzer/CmaActivity;)Landroid/content/SharedPreferences;
    move-result-object v0
    invoke-static {v0}, Lcom/cma/analyzer/CmaActivity;->getStoredUrl(Landroid/content/SharedPreferences;)Ljava/lang/String;
    move-result-object v0
    const/4 v1, 0x1
    invoke-static {v1, v0}, Lcom/cma/analyzer/CmaActivity$Bridge;->result(ZLjava/lang/String;)Ljava/lang/String;
    move-result-object v0
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0
    return-object v0
    :catch_0
    move-exception v0
    const-string v0, "{\"ok\":false,\"error\":\"prefs\"}"
    return-object v0
.end method

.method public setServerUrl(Ljava/lang/String;)Ljava/lang/String;
    .registers 4
    :try_start_0
    iget-object v0, p0, Lcom/cma/analyzer/CmaActivity$Bridge;->this$0:Lcom/cma/analyzer/CmaActivity;
    invoke-virtual {v0, p1}, Lcom/cma/analyzer/CmaActivity;->setServerUrl(Ljava/lang/String;)Ljava/lang/String;
    move-result-object v0
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0
    return-object v0
    :catch_0
    move-exception v0
    const-string v0, "{\"ok\":false,\"error\":\"url\"}"
    return-object v0
.end method

# ---------------- JWT-сессия ----------------

.method public getToken()Ljava/lang/String;
    .registers 4
    :try_start_0
    iget-object v0, p0, Lcom/cma/analyzer/CmaActivity$Bridge;->this$0:Lcom/cma/analyzer/CmaActivity;
    invoke-static {v0}, Lcom/cma/analyzer/CmaActivity;->prefsAccessor(Lcom/cma/analyzer/CmaActivity;)Landroid/content/SharedPreferences;
    move-result-object v0
    const-string v1, "jwt_token"
    const-string v2, ""
    invoke-interface {v0, v1, v2}, Landroid/content/SharedPreferences;->getString(Ljava/lang/String;Ljava/lang/String;)Ljava/lang/String;
    move-result-object v0
    const/4 v1, 0x1
    invoke-static {v1, v0}, Lcom/cma/analyzer/CmaActivity$Bridge;->result(ZLjava/lang/String;)Ljava/lang/String;
    move-result-object v0
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0
    return-object v0
    :catch_0
    move-exception v0
    const-string v0, "{\"ok\":false,\"error\":\"token\"}"
    return-object v0
.end method

.method public setToken(Ljava/lang/String;)Ljava/lang/String;
    .registers 5
    :try_start_0
    iget-object v0, p0, Lcom/cma/analyzer/CmaActivity$Bridge;->this$0:Lcom/cma/analyzer/CmaActivity;
    invoke-static {v0}, Lcom/cma/analyzer/CmaActivity;->prefsAccessor(Lcom/cma/analyzer/CmaActivity;)Landroid/content/SharedPreferences;
    move-result-object v0
    invoke-interface {v0}, Landroid/content/SharedPreferences;->edit()Landroid/content/SharedPreferences$Editor;
    move-result-object v0
    const-string v1, "jwt_token"
    invoke-interface {v0, v1, p1}, Landroid/content/SharedPreferences$Editor;->putString(Ljava/lang/String;Ljava/lang/String;)Landroid/content/SharedPreferences$Editor;
    move-result-object v0
    invoke-interface {v0}, Landroid/content/SharedPreferences$Editor;->apply()V
    const/4 v0, 0x1
    const/4 v1, 0x0
    invoke-static {v0, v1}, Lcom/cma/analyzer/CmaActivity$Bridge;->result(ZLjava/lang/String;)Ljava/lang/String;
    move-result-object v0
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0
    return-object v0
    :catch_0
    move-exception v0
    const-string v0, "{\"ok\":false,\"error\":\"token\"}"
    return-object v0
.end method

# ---------------- действия устройства ----------------

.method public openExternal(Ljava/lang/String;)Ljava/lang/String;
    .registers 6
    :try_start_0
    invoke-static {p1}, Landroid/net/Uri;->parse(Ljava/lang/String;)Landroid/net/Uri;
    move-result-object v0
    new-instance v1, Landroid/content/Intent;
    const-string v2, "android.intent.action.VIEW"
    invoke-direct {v1, v2, v0}, Landroid/content/Intent;-><init>(Ljava/lang/String;Landroid/net/Uri;)V
    const/high16 v2, 0x10000000
    invoke-virtual {v1, v2}, Landroid/content/Intent;->addFlags(I)Landroid/content/Intent;
    iget-object v2, p0, Lcom/cma/analyzer/CmaActivity$Bridge;->this$0:Lcom/cma/analyzer/CmaActivity;
    invoke-virtual {v2, v1}, Lcom/cma/analyzer/CmaActivity;->startActivity(Landroid/content/Intent;)V
    const/4 v0, 0x1
    const/4 v1, 0x0
    invoke-static {v0, v1}, Lcom/cma/analyzer/CmaActivity$Bridge;->result(ZLjava/lang/String;)Ljava/lang/String;
    move-result-object v0
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0
    return-object v0
    :catch_0
    move-exception v0
    const-string v0, "{\"ok\":false,\"error\":\"intent\"}"
    return-object v0
.end method

.method public notify(Ljava/lang/String;Ljava/lang/String;)Ljava/lang/String;
    .registers 8
    :try_start_0
    iget-object v0, p0, Lcom/cma/analyzer/CmaActivity$Bridge;->this$0:Lcom/cma/analyzer/CmaActivity;
    const-string v1, "notification"
    invoke-virtual {v0, v1}, Lcom/cma/analyzer/CmaActivity;->getSystemService(Ljava/lang/String;)Ljava/lang/Object;
    move-result-object v1
    check-cast v1, Landroid/app/NotificationManager;
    new-instance v2, Landroid/app/Notification$Builder;
    const-string v3, "channel_cma"
    invoke-direct {v2, v0, v3}, Landroid/app/Notification$Builder;-><init>(Landroid/content/Context;Ljava/lang/String;)V
    invoke-virtual {v2, p1}, Landroid/app/Notification$Builder;->setContentTitle(Ljava/lang/CharSequence;)Landroid/app/Notification$Builder;
    move-result-object v2
    invoke-virtual {v2, p2}, Landroid/app/Notification$Builder;->setContentText(Ljava/lang/CharSequence;)Landroid/app/Notification$Builder;
    move-result-object v2
    const v3, 0x1080093
    invoke-virtual {v2, v3}, Landroid/app/Notification$Builder;->setSmallIcon(I)Landroid/app/Notification$Builder;
    move-result-object v2
    const/4 v3, 0x1
    invoke-virtual {v2, v3}, Landroid/app/Notification$Builder;->setAutoCancel(Z)Landroid/app/Notification$Builder;
    move-result-object v2
    invoke-virtual {v2}, Landroid/app/Notification$Builder;->build()Landroid/app/Notification;
    move-result-object v2
    const/4 v3, 0x2
    invoke-virtual {v1, v3, v2}, Landroid/app/NotificationManager;->notify(ILandroid/app/Notification;)V
    const/4 v0, 0x1
    const/4 v1, 0x0
    invoke-static {v0, v1}, Lcom/cma/analyzer/CmaActivity$Bridge;->result(ZLjava/lang/String;)Ljava/lang/String;
    move-result-object v0
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0
    return-object v0
    :catch_0
    move-exception v0
    const-string v0, "{\"ok\":false,\"error\":\"notify\"}"
    return-object v0
.end method

.method public getDeviceInfo()Ljava/lang/String;
    .registers 7
    :try_start_0
    new-instance v0, Lorg/json/JSONObject;
    invoke-direct {v0}, Lorg/json/JSONObject;-><init>()V
    const-string v1, "ok"
    const/4 v2, 0x1
    invoke-virtual {v0, v1, v2}, Lorg/json/JSONObject;->put(Ljava/lang/String;Z)Lorg/json/JSONObject;
    const-string v1, "platform"
    const-string v2, "Android"
    invoke-virtual {v0, v1, v2}, Lorg/json/JSONObject;->put(Ljava/lang/String;Ljava/lang/Object;)Lorg/json/JSONObject;
    const-string v1, "model"
    sget-object v2, Landroid/os/Build;->MODEL:Ljava/lang/String;
    invoke-virtual {v0, v1, v2}, Lorg/json/JSONObject;->put(Ljava/lang/String;Ljava/lang/Object;)Lorg/json/JSONObject;
    const-string v1, "sdk"
    sget v2, Landroid/os/Build$VERSION;->SDK_INT:I
    invoke-virtual {v0, v1, v2}, Lorg/json/JSONObject;->put(Ljava/lang/String;I)Lorg/json/JSONObject;
    const-string v1, "app"
    const-string v2, "CMA Android Client 1.0.0"
    invoke-virtual {v0, v1, v2}, Lorg/json/JSONObject;->put(Ljava/lang/String;Ljava/lang/Object;)Lorg/json/JSONObject;
    invoke-virtual {v0}, Lorg/json/JSONObject;->toString()Ljava/lang/String;
    move-result-object v0
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0
    return-object v0
    :catch_0
    move-exception v0
    const-string v0, "{\"ok\":false,\"error\":\"device\"}"
    return-object v0
.end method
