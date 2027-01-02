.class public Lcom/cma/analyzer/CmaActivity$Client;
.super Landroid/webkit/WebViewClient;

# При ошибке подключения к Backend показываем экран ввода адреса,
# вместо пустой страницы ошибки Android.

.field final synthetic this$0:Lcom/cma/analyzer/CmaActivity;

.method public constructor <init>(Lcom/cma/analyzer/CmaActivity;)V
    .registers 3
    iput-object p1, p0, Lcom/cma/analyzer/CmaActivity$Client;->this$0:Lcom/cma/analyzer/CmaActivity;
    invoke-direct {p0}, Landroid/webkit/WebViewClient;-><init>()V
    return-void
.end method

.method public onReceivedError(Landroid/webkit/WebView;Landroid/webkit/WebResourceRequest;Landroid/webkit/WebResourceError;)V
    .registers 8
    invoke-super {p0, p1, p2, p3}, Landroid/webkit/WebViewClient;->onReceivedError(Landroid/webkit/WebView;Landroid/webkit/WebResourceRequest;Landroid/webkit/WebResourceError;)V
    invoke-interface {p2}, Landroid/webkit/WebResourceRequest;->isForMainFrame()Z
    move-result v0
    if-nez v0, :cond_done
    iget-object v1, p0, Lcom/cma/analyzer/CmaActivity$Client;->this$0:Lcom/cma/analyzer/CmaActivity;
    invoke-virtual {v1}, Lcom/cma/analyzer/CmaActivity;->loadSetupShell()V
    :cond_done
    return-void
.end method

.method public onReceivedError(Landroid/webkit/WebView;ILjava/lang/String;Ljava/lang/String;)V
    .registers 10
    invoke-super {p0, p1, p2, p3, p4}, Landroid/webkit/WebViewClient;->onReceivedError(Landroid/webkit/WebView;ILjava/lang/String;Ljava/lang/String;)V
    const-string v0, "CMA"
    new-instance v1, Ljava/lang/StringBuilder;
    const-string v2, "WebView error "
    invoke-direct {v1, v2}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V
    invoke-virtual {v1, p2}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;
    const-string v2, ": "
    invoke-virtual {v1, v2}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;
    invoke-virtual {v1, p3}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;
    invoke-virtual {v1}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;
    move-result-object v1
    invoke-static {v0, v1}, Landroid/util/Log;->w(Ljava/lang/String;Ljava/lang/String;)I
    return-void
.end method
