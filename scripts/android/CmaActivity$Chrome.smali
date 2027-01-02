.class public Lcom/cma/analyzer/CmaActivity$Chrome;
.super Landroid/webkit/WebChromeClient;

# Заголовок окна Android повторяет title страницы пульта
# (и показывает прогресс загрузки в заголовке при первом открытии).

.field final synthetic this$0:Lcom/cma/analyzer/CmaActivity;

.method public constructor <init>(Lcom/cma/analyzer/CmaActivity;)V
    .registers 2
    iput-object p1, p0, Lcom/cma/analyzer/CmaActivity$Chrome;->this$0:Lcom/cma/analyzer/CmaActivity;
    invoke-direct {p0}, Landroid/webkit/WebChromeClient;-><init>()V
    return-void
.end method

.method public onReceivedTitle(Landroid/webkit/WebView;Ljava/lang/String;)V
    .registers 5
    invoke-super {p0, p1, p2}, Landroid/webkit/WebChromeClient;->onReceivedTitle(Landroid/webkit/WebView;Ljava/lang/String;)V
    :try_start_0
    iget-object v0, p0, Lcom/cma/analyzer/CmaActivity$Chrome;->this$0:Lcom/cma/analyzer/CmaActivity;
    invoke-virtual {v0, p2}, Lcom/cma/analyzer/CmaActivity;->setTitle(Ljava/lang/CharSequence;)V
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0
    return-void
    :catch_0
    move-exception v0
    return-void
.end method

.method public onProgressChanged(Landroid/webkit/WebView;I)V
    .registers 6
    invoke-super {p0, p1, p2}, Landroid/webkit/WebChromeClient;->onProgressChanged(Landroid/webkit/WebView;I)V
    :try_start_0
    const/16 v0, 0x64
    if-ne p2, v0, :cond_done
    iget-object v0, p0, Lcom/cma/analyzer/CmaActivity$Chrome;->this$0:Lcom/cma/analyzer/CmaActivity;
    const-string v1, "CMA — Crypto Market Analyzer"
    invoke-virtual {v0, v1}, Lcom/cma/analyzer/CmaActivity;->setTitle(Ljava/lang/CharSequence;)V
    :cond_done
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0
    return-void
    :catch_0
    move-exception v0
    return-void
.end method
