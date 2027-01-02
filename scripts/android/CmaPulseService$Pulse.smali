.class public Lcom/cma/analyzer/CmaPulseService$Pulse;
.super Ljava/lang/Object;
.implements Ljava/lang/Runnable;

# Фоновый пульс: раз в 15 секунд проверяет доступность CMA Backend
# (GET <server_url>/api/health, таймаут 2 с) и завершается, когда сервис остановлен.

.field final synthetic this$0:Lcom/cma/analyzer/CmaPulseService;

.method public constructor <init>(Lcom/cma/analyzer/CmaPulseService;)V
    .registers 2
    iput-object p1, p0, Lcom/cma/analyzer/CmaPulseService$Pulse;->this$0:Lcom/cma/analyzer/CmaPulseService;
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    return-void
.end method

.method public run()V
    .registers 6
    :cond_loop
    iget-object v0, p0, Lcom/cma/analyzer/CmaPulseService$Pulse;->this$0:Lcom/cma/analyzer/CmaPulseService;
    iget-boolean v1, v0, Lcom/cma/analyzer/CmaPulseService;->running:Z
    if-eqz v1, :cond_end
    :try_start_0
    invoke-virtual {v0}, Lcom/cma/analyzer/CmaPulseService;->checkHealth()Z
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0
    :cond_sleep
    :try_start_1
    const-wide/16 v2, 0x3a98
    invoke-static {v2, v3}, Ljava/lang/Thread;->sleep(J)V
    :try_end_1
    .catch Ljava/lang/Exception; {:try_start_1 .. :try_end_1} :catch_1
    goto :cond_loop
    :cond_end
    return-void
    :catch_0
    move-exception v1
    goto :cond_sleep
    :catch_1
    move-exception v1
    goto :cond_loop
.end method
