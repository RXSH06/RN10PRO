.class public final Lcom/miui/packageInstaller/rxsh/L10n;
.super Ljava/lang/Object;
.source "L10n.java"

# RXSH: the install-source warning text (RiskControlRules) comes from Xiaomi's China
# server in Chinese. Replace Chinese server text with English; keep anything else.
# kind: 0 title, 1 content, 2 left button, 3 right button

.method public static fix(Ljava/lang/String;I)Ljava/lang/String;
    .registers 4

    if-nez p0, :check
    return-object p0

    :check
    const-string v0, "[㐀-鿿]"
    invoke-static {v0}, Ljava/util/regex/Pattern;->compile(Ljava/lang/String;)Ljava/util/regex/Pattern;
    move-result-object v0
    invoke-virtual {v0, p0}, Ljava/util/regex/Pattern;->matcher(Ljava/lang/CharSequence;)Ljava/util/regex/Matcher;
    move-result-object v0
    invoke-virtual {v0}, Ljava/util/regex/Matcher;->find()Z
    move-result v0
    if-nez v0, :english
    return-object p0

    :english
    packed-switch p1, :kinds
    return-object p0

    :title
    const-string v0, "#app is trying to install an app"
    return-object v0

    :content
    const-string v0, "#auth_type"
    invoke-virtual {p0, v0}, Ljava/lang/String;->contains(Ljava/lang/CharSequence;)Z
    move-result v0
    if-eqz v0, :plain
    const-string v0, "For your security, #auth_type is required before this app can be installed."
    return-object v0
    :plain
    const-string v0, "This app is provided by a third party, which is responsible for its services. Your personal information may be collected by the third party. If you have any questions, contact the app provider."
    return-object v0

    :left
    const-string v0, "Cancel"
    return-object v0

    :right
    const-string v0, "验证"
    invoke-virtual {p0, v0}, Ljava/lang/String;->contains(Ljava/lang/CharSequence;)Z
    move-result v0
    if-eqz v0, :cont
    const-string v0, "Verify"
    return-object v0
    :cont
    const-string v0, "Continue"
    return-object v0

    :kinds
    .packed-switch 0x0
        :title
        :content
        :left
        :right
    .end packed-switch
.end method
