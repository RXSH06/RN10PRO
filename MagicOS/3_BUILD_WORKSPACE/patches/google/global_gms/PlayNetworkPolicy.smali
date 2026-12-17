.class public final LPlayNetworkPolicy;
.super Ljava/lang/Object;

.method public static main([Ljava/lang/String;)V
    .registers 12
    const/4 v0, 0x0
    aget-object v1, p0, v0
    invoke-static {v1}, Ljava/lang/Integer;->parseInt(Ljava/lang/String;)I
    move-result v2
    const/4 v1, 0x1
    array-length v3, p0
    const-string v4, "netpolicy"
    invoke-static {v4}, Landroid/os/ServiceManager;->getService(Ljava/lang/String;)Landroid/os/IBinder;
    move-result-object v4
    invoke-static {}, Landroid/os/Parcel;->obtain()Landroid/os/Parcel;
    move-result-object v5
    invoke-static {}, Landroid/os/Parcel;->obtain()Landroid/os/Parcel;
    move-result-object v6
    if-ne v3, v1, :allow
    const/16 v7, 0x3eb
    invoke-virtual {v5, v2}, Landroid/os/Parcel;->writeInt(I)V
    const/4 v2, -0x1
    invoke-virtual {v5, v2}, Landroid/os/Parcel;->writeInt(I)V
    goto :send

    :allow
    const/16 v7, 0x3ea
    invoke-virtual {v5, v1}, Landroid/os/Parcel;->writeInt(I)V
    new-array v8, v1, [I
    aput v2, v8, v0
    invoke-virtual {v5, v8}, Landroid/os/Parcel;->writeIntArray([I)V
    aput v1, v8, v0
    invoke-virtual {v5, v8}, Landroid/os/Parcel;->writeIntArray([I)V

    :send
    invoke-interface {v4, v7, v5, v6, v0}, Landroid/os/IBinder;->transact(ILandroid/os/Parcel;Landroid/os/Parcel;I)Z
    move-result v2
    if-eqz v2, :fail
    invoke-virtual {v6}, Landroid/os/Parcel;->readException()V
    invoke-virtual {v6}, Landroid/os/Parcel;->readBoolean()Z
    move-result v2
    sget-object v3, Ljava/lang/System;->out:Ljava/io/PrintStream;
    invoke-virtual {v3, v2}, Ljava/io/PrintStream;->println(Z)V
    invoke-virtual {v5}, Landroid/os/Parcel;->recycle()V
    invoke-virtual {v6}, Landroid/os/Parcel;->recycle()V
    return-void

    :fail
    invoke-static {v1}, Ljava/lang/System;->exit(I)V
    return-void
.end method
