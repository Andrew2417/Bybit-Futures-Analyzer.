.class public Lcom/cma/analyzer/CmaPulseService;
.super Landroid/app/Service;

# Foreground-сервис CMA: держит уведомление «CMA работает» и раз в 15 секунд
# проверяет доступность <server_url>/api/health. Бизнес-логика живёт на Backend.

.field public running:Z
.field private pulse:Ljava/lang/Thread;

.method public constructor <init>()V
    .registers 2
    invoke-direct {p0}, Landroid/app/Service;-><init>()V
    return-void
.end method

.method public onCreate()V
    .registers 6
    invoke-super {p0}, Landroid/app/Service;->onCreate()V
    const/4 v0, 0x1
    iput-boolean v0, p0, Lcom/cma/analyzer/CmaPulseService;->running:Z
    invoke-virtual {p0}, Lcom/cma/analyzer/CmaPulseService;->showNotification()V
    new-instance v1, Lcom/cma/analyzer/CmaPulseService$Pulse;
    invoke-direct {v1, p0}, Lcom/cma/analyzer/CmaPulseService$Pulse;-><init>(Lcom/cma/analyzer/CmaPulseService;)V
    new-instance v2, Ljava/lang/Thread;
    invoke-direct {v2, v1}, Ljava/lang/Thread;-><init>(Ljava/lang/Runnable;)V
    const-string v3, "cma-pulse"
    invoke-virtual {v2, v3}, Ljava/lang/Thread;->setName(Ljava/lang/String;)V
    iput-object v2, p0, Lcom/cma/analyzer/CmaPulseService;->pulse:Ljava/lang/Thread;
    :try_start_0
    invoke-virtual {v2}, Ljava/lang/Thread;->start()V
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0
    return-void
    :catch_0
    move-exception v0
    return-void
.end method

.method public showNotification()V
    .registers 4
    :try_start_0
    new-instance v0, Landroid/app/Notification$Builder;
    const-string v1, "channel_cma"
    invoke-direct {v0, p0, v1}, Landroid/app/Notification$Builder;-><init>(Landroid/content/Context;Ljava/lang/String;)V
    const-string v1, "CMA — мониторинг связи"
    invoke-virtual {v0, v1}, Landroid/app/Notification$Builder;->setContentTitle(Ljava/lang/CharSequence;)Landroid/app/Notification$Builder;
    move-result-object v0
    const-string v1, "Пульс CMA Backend каждые 15 секунд"
    invoke-virtual {v0, v1}, Landroid/app/Notification$Builder;->setContentText(Ljava/lang/CharSequence;)Landroid/app/Notification$Builder;
    move-result-object v0
    const v1, 0x1080093
    invoke-virtual {v0, v1}, Landroid/app/Notification$Builder;->setSmallIcon(I)Landroid/app/Notification$Builder;
    move-result-object v0
    const/4 v1, 0x1
    invoke-virtual {v0, v1}, Landroid/app/Notification$Builder;->setOngoing(Z)Landroid/app/Notification$Builder;
    move-result-object v0
    invoke-virtual {v0}, Landroid/app/Notification$Builder;->build()Landroid/app/Notification;
    move-result-object v0
    const/4 v1, 0x1
    invoke-virtual {p0, v1, v0}, Lcom/cma/analyzer/CmaPulseService;->startForeground(ILandroid/app/Notification;)V
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0
    return-void
    :catch_0
    move-exception v0
    return-void
.end method

.method public checkHealth()Z
    .registers 8
    :try_start_0
    const-string v0, "cma_settings"
    const/4 v1, 0x0
    invoke-virtual {p0, v0, v1}, Lcom/cma/analyzer/CmaPulseService;->getSharedPreferences(Ljava/lang/String;I)Landroid/content/SharedPreferences;
    move-result-object v0
    const-string v1, "server_url"
    const-string v2, ""
    invoke-interface {v0, v1, v2}, Landroid/content/SharedPreferences;->getString(Ljava/lang/String;Ljava/lang/String;)Ljava/lang/String;
    move-result-object v0
    invoke-virtual {v0}, Ljava/lang/String;->length()I
    move-result v1
    if-nez v1, :cond_url
    const/4 v0, 0x0
    return v0
    :cond_url
    new-instance v1, Ljava/net/URL;
    new-instance v2, Ljava/lang/StringBuilder;
    invoke-direct {v2}, Ljava/lang/StringBuilder;-><init>()V
    invoke-virtual {v2, v0}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;
    const-string v3, "/api/health"
    invoke-virtual {v2, v3}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;
    invoke-virtual {v2}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;
    move-result-object v2
    invoke-direct {v1, v2}, Ljava/net/URL;-><init>(Ljava/lang/String;)V
    invoke-virtual {v1}, Ljava/net/URL;->openConnection()Ljava/net/URLConnection;
    move-result-object v1
    check-cast v1, Ljava/net/HttpURLConnection;
    const/4 v2, 0x0
    invoke-virtual {v1, v2}, Ljava/net/HttpURLConnection;->setUseCaches(Z)V
    const/16 v2, 0x7d0
    invoke-virtual {v1, v2}, Ljava/net/HttpURLConnection;->setConnectTimeout(I)V
    const/16 v2, 0x7d0
    invoke-virtual {v1, v2}, Ljava/net/HttpURLConnection;->setReadTimeout(I)V
    invoke-virtual {v1}, Ljava/net/HttpURLConnection;->getResponseCode()I
    move-result v2
    invoke-virtual {v1}, Ljava/net/HttpURLConnection;->disconnect()V
    const/16 v1, 0xc8
    if-ne v2, v1, :cond_fail
    const/4 v0, 0x1
    return v0
    :cond_fail
    const/4 v0, 0x0
    return v0
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0
    :catch_0
    move-exception v0
    const/4 v0, 0x0
    return v0
.end method

.method public onStartCommand(Landroid/content/Intent;II)I
    .registers 5
    const/4 v0, 0x1
    return v0
.end method

.method public onBind(Landroid/content/Intent;)Landroid/os/IBinder;
    .registers 2
    const/4 v0, 0x0
    return-object v0
.end method

.method public onDestroy()V
    .registers 3
    const/4 v0, 0x0
    iput-boolean v0, p0, Lcom/cma/analyzer/CmaPulseService;->running:Z
    :try_start_0
    const/4 v1, 0x1
    invoke-virtual {p0, v1}, Lcom/cma/analyzer/CmaPulseService;->stopForeground(Z)V
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0
    return-void
    :catch_0
    move-exception v0
    return-void
.end method
