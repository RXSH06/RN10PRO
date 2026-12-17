.class public final Lcom/android/quicksearchbox/rxsh/GoogleEngine;
.super Ljava/lang/Object;
.source "GoogleEngine.java"

# RXSH: add Google to every search-engine list (built-in or from Xiaomi's server)

.method public static add(Ljava/util/ArrayList;)V
    .registers 14

    if-nez p0, :ok
    return-void

    :ok
    invoke-virtual {p0}, Ljava/util/ArrayList;->size()I
    move-result v0
    const/4 v1, 0x0

    :loop
    if-ge v1, v0, :insert
    invoke-virtual {p0, v1}, Ljava/util/ArrayList;->get(I)Ljava/lang/Object;
    move-result-object v2
    instance-of v3, v2, Lcom/android/quicksearchbox/xiaomi/searchengine/h;
    if-eqz v3, :next
    check-cast v2, Lcom/android/quicksearchbox/xiaomi/searchengine/h;
    iget-object v2, v2, Lcom/android/quicksearchbox/xiaomi/searchengine/h;->a:Ljava/lang/String;
    const-string v3, "google"
    invoke-virtual {v3, v2}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z
    move-result v3
    if-eqz v3, :next
    return-void

    :next
    add-int/lit8 v1, v1, 0x1
    goto :loop

    :insert
    new-instance v2, Lcom/android/quicksearchbox/xiaomi/searchengine/h;
    const-string v3, "google"
    const-string v4, "rxsh"
    const/4 v5, 0x1
    const-string v6, "https://www.google.com/search?q={searchTerms}"
    const-string v7, "file:///android_asset/websearch-default/google"
    const-string v8, "Google"
    const-string v9, "Google"
    const-string v10, "Google"
    const-string v11, "Google"
    const-string v12, "Google"
    invoke-direct/range {v2 .. v12}, Lcom/android/quicksearchbox/xiaomi/searchengine/h;-><init>(Ljava/lang/String;Ljava/lang/String;ZLjava/lang/String;Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;)V
    const/4 v0, 0x0
    invoke-virtual {p0, v0, v2}, Ljava/util/ArrayList;->add(ILjava/lang/Object;)V
    return-void
.end method
