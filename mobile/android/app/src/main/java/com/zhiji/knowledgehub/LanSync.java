package com.zhiji.knowledgehub;

import android.content.Context;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.os.Build;
import org.json.*;
import java.io.*;
import java.net.*;
import java.security.*;
import java.security.cert.*;
import java.util.*;
import javax.net.ssl.*;

final class LanSync {
    static final String UUID_SQL="lower(hex(randomblob(4))||'-'||hex(randomblob(2))||'-4'||substr(hex(randomblob(2)),2)||'-a'||substr(hex(randomblob(2)),2)||'-'||hex(randomblob(6)))";
    static final long ONLINE_WINDOW_MS=90_000L;

    static class AuthException extends IOException {
        AuthException(String message){super(message);}
    }
    static class ProtocolException extends IOException {
        ProtocolException(String message){super(message);}
    }
    static class WifiRequiredException extends IOException {
        WifiRequiredException(String message){super(message);}
    }

    static void install(SQLiteDatabase db){
        db.execSQL("CREATE TABLE IF NOT EXISTS lan_meta(k TEXT PRIMARY KEY,v TEXT NOT NULL)");
        if(!get(db,"installed","").isEmpty())return;
        db.execSQL("CREATE TABLE lan_heads(uid TEXT PRIMARY KEY,rev INTEGER NOT NULL)");
        db.execSQL("CREATE TABLE lan_queue(n INTEGER PRIMARY KEY AUTOINCREMENT,op TEXT UNIQUE,uid TEXT,base INTEGER,doc TEXT)");
        db.execSQL("CREATE INDEX lan_pending ON lan_queue(uid,n)");
        String queue="INSERT INTO lan_queue(op,uid,base,doc) VALUES("+UUID_SQL+",NEW.id,CASE WHEN EXISTS(SELECT 1 FROM lan_queue WHERE uid=NEW.id) THEN -1 ELSE coalesce((SELECT rev FROM lan_heads WHERE uid=NEW.id),0) END, NEW.document);";
        for(String event:new String[]{"INSERT","UPDATE"})db.execSQL("CREATE TRIGGER lan_"+event+" AFTER "+event+" ON notes WHEN NOT EXISTS(SELECT 1 FROM lan_meta WHERE k='applying') BEGIN "+queue+" END");
        db.execSQL("INSERT INTO lan_queue(op,uid,base,doc) SELECT "+UUID_SQL+",id,0,document FROM notes");
        set(db,"installed","1");
    }
    static final ThreadLocal<java.util.function.BiConsumer<String,Integer>> progress = new ThreadLocal<>();
    static void set(SQLiteDatabase db,String k,String v){
        db.execSQL("INSERT OR REPLACE INTO lan_meta VALUES(?,?)",new Object[]{k,v});
        if ("transferPercent".equals(k) && progress.get()!=null)
            progress.get().accept(get(db,"transfer",""),Integer.parseInt(v));
    }
    static String get(SQLiteDatabase db,String k,String fallback){
        try(Cursor c=db.rawQuery("SELECT v FROM lan_meta WHERE k=?",new String[]{k})){return c.moveToFirst()?c.getString(0):fallback;}
    }
    static long head(SQLiteDatabase db,String uid){
        try(Cursor c=db.rawQuery("SELECT rev FROM lan_heads WHERE uid=?",new String[]{uid})){return c.moveToFirst()?c.getLong(0):0;}
    }
    static void ensureHistoryTable(SQLiteDatabase db){
        db.execSQL("CREATE TABLE IF NOT EXISTS lan_history(id INTEGER PRIMARY KEY,at INTEGER NOT NULL,ok INTEGER NOT NULL,summary TEXT NOT NULL DEFAULT '')");
        boolean hasSummary=false;
        try(Cursor c=db.rawQuery("PRAGMA table_info(lan_history)",null)){
            while(c.moveToNext())if("summary".equals(c.getString(1)))hasSummary=true;
        }
        if(!hasSummary)db.execSQL("ALTER TABLE lan_history ADD COLUMN summary TEXT NOT NULL DEFAULT ''");
    }
    static void recordHistory(SQLiteDatabase db,boolean ok,String summary){
        ensureHistoryTable(db);
        db.execSQL("INSERT INTO lan_history(at,ok,summary) VALUES(?,?,?)",new Object[]{System.currentTimeMillis(),ok?1:0,summary==null?"":summary});
        db.execSQL("DELETE FROM lan_history WHERE id NOT IN (SELECT id FROM lan_history ORDER BY id DESC LIMIT 30)");
    }
    static boolean isOnWifi(Context ctx){
        try{
            ConnectivityManager cm=(ConnectivityManager)ctx.getSystemService(Context.CONNECTIVITY_SERVICE);
            if(cm==null)return false;
            Network active=cm.getActiveNetwork();
            if(active==null)return false;
            NetworkCapabilities caps=cm.getNetworkCapabilities(active);
            if(caps==null)return false;
            return caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI);
        }catch(Exception e){
            return false;
        }
    }
    static JSONObject projection(JSONObject note)throws Exception{
        JSONObject d=new JSONObject();for(String k:new String[]{"id","title","body","category","tags","created","updated","deleted"})d.put(k,note.get(k));for(String k:new String[]{"pinned","noteDate","sourceType","summary"})if(note.has(k))d.put(k,note.get(k));
        d.put("files",note.has("files")?note.getJSONArray("files"):new JSONArray());return d;
    }
    static JSONObject prepare(SQLiteDatabase db)throws Exception{
        JSONObject req=new JSONObject().put("protocol",1).put("checkpoint",Long.parseLong(get(db,"checkpoint","0")));
        try(Cursor c=db.rawQuery("SELECT n,op,uid,base,doc FROM lan_queue ORDER BY n LIMIT 1",null)){
            if(c.moveToFirst()){
                long base=c.getLong(3);
                if(base<0){base=head(db,c.getString(2));db.execSQL("UPDATE lan_queue SET base=? WHERE n=?",new Object[]{base,c.getLong(0)});}
                req.put("push",new JSONObject().put("op",c.getString(1)).put("base",base).put("doc",projection(new JSONObject(c.getString(4)))));
            }
        }
        return req;
    }
    static void receive(SQLiteDatabase db,JSONObject req,JSONObject reply)throws Exception{
        if(reply.getInt("protocol")!=1)throw new ProtocolException("同步协议不兼容");
        JSONObject sent=req.optJSONObject("push"),ack=reply.optJSONObject("receipt");
        if(sent!=null){
            if(ack==null||!sent.getString("op").equals(ack.getString("op")))throw new IOException("缺少操作确认");
            db.delete("lan_queue","op=?",new String[]{sent.getString("op")});
            String uid=sent.getJSONObject("doc").getString("id");
            // A second offline edit descends from an acknowledged push, never from an unrelated incoming revision.
            db.execSQL("UPDATE lan_queue SET base=? WHERE n=(SELECT min(n) FROM lan_queue WHERE uid=? AND base=-1)",new Object[]{ack.getBoolean("conflict")?sent.getLong("base"):ack.getLong("seq"),uid});
            if(ack.getBoolean("conflict"))set(db,"notice","存在并发修改，两份内容已保留，请在冲突管理中比较处理。");
        }
        set(db,"applying","1");
        JSONArray changes=reply.getJSONArray("changes");long checkpoint=req.getLong("checkpoint");
        for(int i=0;i<changes.length();i++){
            JSONObject change=changes.getJSONObject(i),d=change.getJSONObject("doc");String uid=d.getString("id");long seq=change.getLong("seq");
            Vault.checkDocument(d);
            if(seq<=checkpoint)throw new IOException("同步序号无效");checkpoint=seq;
            boolean pending;
            try(Cursor c=db.rawQuery("SELECT 1 FROM lan_queue WHERE uid=? LIMIT 1",new String[]{uid})){pending=c.moveToFirst();}
            if(!pending){
                String raw=Vault.previous(db,uid);JSONObject note=raw==null?new JSONObject():new JSONObject(raw);
                // Account history arrives by its stable history ID. Do not duplicate it for every echoed revision.
                if(WorkspaceClient.transfer.get()==null && raw!=null&&!projection(note).toString().equals(d.toString()))Vault.remember(db,uid,raw);
                for(Iterator<String> k=d.keys();k.hasNext();){String key=k.next();note.put(key,d.get(key));}
                db.execSQL("INSERT OR REPLACE INTO notes VALUES(?,?)",new Object[]{uid,note.toString()});
            }
            db.execSQL("INSERT OR REPLACE INTO lan_heads VALUES(?,?)",new Object[]{uid,seq});
        }
        set(db,"checkpoint",Long.toString(checkpoint));db.delete("lan_meta","k='applying'",null);
    }
    static JSONObject request(String host,int port,String pin,String route,String token,JSONObject payload)throws Exception{
        if(!host.matches("[0-9]{1,3}(\\.[0-9]{1,3}){3}")||port<1||port>65535||!pin.matches("[0-9a-f]{64}"))throw new IOException("局域网地址或指纹无效");
        InetAddress addr=InetAddress.getByName(host);
        if(!(addr instanceof Inet4Address)||!addr.isSiteLocalAddress())throw new IOException("仅允许连接私有局域网 IPv4 地址");
        SSLContext ssl=SSLContext.getInstance("TLS");
        X509TrustManager manager=new X509TrustManager(){
            public X509Certificate[] getAcceptedIssuers(){return new X509Certificate[0];}
            public void checkClientTrusted(X509Certificate[] chain,String auth)throws CertificateException{throw new CertificateException();}
            public void checkServerTrusted(X509Certificate[] chain,String auth)throws CertificateException{
                try{
                    if(chain==null||chain.length<1||chain.length>2)throw new CertificateException("证书链长度无效");
                    for(X509Certificate cert:chain)cert.checkValidity();
                    if(chain.length==1){
                        if(!pin.equals(Vault.hex(MessageDigest.getInstance("SHA-256").digest(chain[0].getEncoded()))))
                            throw new CertificateException("配对证书不匹配");
                    }else{
                        if(chain[1].getBasicConstraints()<0)throw new CertificateException("根证书约束无效");
                        if(!pin.equals(Vault.hex(MessageDigest.getInstance("SHA-256").digest(chain[1].getEncoded()))))
                            throw new CertificateException("配对根证书指纹不匹配");
                        chain[0].verify(chain[1].getPublicKey());
                    }
                }catch(GeneralSecurityException e){throw new CertificateException(e);}
            }
        };
        ssl.init(null,new TrustManager[]{manager},null);
        HttpsURLConnection c=(HttpsURLConnection)new URL("https",host,port,route).openConnection(Proxy.NO_PROXY);
        c.setSSLSocketFactory(ssl.getSocketFactory());c.setInstanceFollowRedirects(false);c.setConnectTimeout(6000);c.setReadTimeout(15000);
        c.setRequestMethod("POST");c.setDoOutput(true);c.setRequestProperty("Content-Type","application/json");
        if(!token.isEmpty())c.setRequestProperty("Authorization","Bearer "+token);
        try{byte[] bytes=payload.toString().getBytes("UTF-8");c.setFixedLengthStreamingMode(bytes.length);
            try(OutputStream out=c.getOutputStream()){out.write(bytes);}
            int code=c.getResponseCode();
            if(route.equals("/pair") || route.equals("/pair/checked")){
                if(code==403)throw new IOException("配对邀请无效、已用过或已过期，请在电脑重新生成（HTTP 403）");
                if(code==409)throw new IOException("本机已绑定其他电脑资料库。请打开原电脑上的同一资料库，现有资料和授权未改变。");
                if(code==404 && route.equals("/pair/checked"))
                    throw new IOException("电脑候选版不支持配对前资料库核对，请先更新电脑候选版。");
            }
            if(code==403)throw new AuthException("同步授权无效或已在电脑端撤销（HTTP 403）");
            if(code==400)throw new ProtocolException("同步请求被拒绝（HTTP 400），请检查协议版本或数据状态");
            if(code!=200)throw new IOException("同步服务返回 "+code);
            try(InputStream in=c.getInputStream();ByteArrayOutputStream out=new ByteArrayOutputStream()){
                byte[] buf=new byte[8192];int n;while((n=in.read(buf))!=-1){if(out.size()+n>4*1024*1024)throw new IOException("同步响应超限");out.write(buf,0,n);}
                JSONObject reply=new JSONObject(out.toString("UTF-8"));
                if(!Integer.valueOf(1).equals(reply.opt("protocol")))throw new ProtocolException("协议版本缺失或不兼容");
                return reply;
            }
        }finally{c.disconnect();}
    }
    static JSONObject rpc(SharedPreferences pref,String path,JSONObject body)throws Exception{
        WorkspaceClient account=WorkspaceClient.transfer.get();
        if(account!=null)return account.rpc(path,body);
        return request(pref.getString("host",""),pref.getInt("port",0),pref.getString("pin",""),path,LanCredentials.token(pref),body);
    }
    static boolean hasMissingBlobsOnLocal(SQLiteDatabase db,JSONObject doc)throws Exception{
        JSONArray files=doc.optJSONArray("files");if(files==null)return false;
        for(int i=0;i<files.length();i++){
            String h=files.getJSONObject(i).getString("hash");
            try(Cursor c=db.rawQuery("SELECT 1 FROM media WHERE hash=? LIMIT 1",new String[]{h})){
                if(!c.moveToFirst())return true;
            }
        }
        return false;
    }
    static void requireFileNetwork(Context ctx,SharedPreferences pref) throws WifiRequiredException {
        if(pref.getBoolean("wifiOnlyAttachments",true)&&!isOnWifi(ctx))
            throw new WifiRequiredException("无法确认 Wi-Fi，附件已暂缓，连接 Wi-Fi 后自动续传");
    }
    static void upload(Context ctx,SQLiteDatabase db,SharedPreferences pref,JSONObject doc)throws Exception{
        JSONArray files=doc.optJSONArray("files");if(files==null||files.length()==0)return;
        for(int i=0;i<files.length();i++){
            String h=files.getJSONObject(i).getString("hash");
            long size;
            try(Cursor c=db.rawQuery("SELECT sum(length(body)) FROM media WHERE hash=?",new String[]{h})){
                c.moveToFirst();if(c.isNull(0))throw new IOException("本地缺少附件原件");size=c.getLong(0);
            }
            JSONObject meta=new JSONObject().put("protocol",1).put("hash",h).put("size",size);
            requireFileNetwork(ctx,pref);
            JSONObject ack=rpc(pref,"/blob/put",meta);
            if(ack.getLong("offset")<0||ack.getLong("offset")>size)throw new IOException("附件确认位置异常");
            if(ack.getBoolean("complete")){
                if(ack.getLong("offset")!=size)throw new IOException("附件确认长度异常");
                continue;
            }
            String name=files.getJSONObject(i).optString("name");
            set(db,"transfer","上传附件 · "+name);set(db,"transferPercent","0");
            long offset=ack.getLong("offset"),read=0;
            try(Cursor c=db.rawQuery("SELECT body FROM media WHERE hash=? ORDER BY part",new String[]{h})){
                while(c.moveToNext()){
                    byte[] block=c.getBlob(0);long end=read+block.length;
                    if(end>offset || size==0){
                        int from=(int)Math.max(0,offset-read);
                        meta.put("data",android.util.Base64.encodeToString(block,from,block.length-from,android.util.Base64.NO_WRAP)).put("offset",offset);
                        requireFileNetwork(ctx,pref);
                        ack=rpc(pref,"/blob/put",meta);
                        offset=ack.getLong("offset");if(offset!=end)throw new IOException("附件传输位置变化，请重试");
                    }
                    read=end;
                    int pct=size>0?(int)Math.min(100,(offset*100)/size):100;
                    set(db,"transfer","上传 "+name+" · "+offset+" / "+size+" 字节");
                    set(db,"transferPercent",Integer.toString(pct));
                }
            }
            if(!ack.getBoolean("complete"))throw new IOException("附件上传未完成");
        }
    }
    static void download(Context ctx,SQLiteDatabase db,SharedPreferences pref,JSONObject doc)throws Exception{
        JSONArray files=doc.optJSONArray("files");if(files==null||files.length()==0)return;
        WorkspaceClient active=WorkspaceClient.transfer.get();
        File dir=new File(ctx.getCacheDir(),active==null?"lan-parts":"account-parts-"+active.uid);if(!dir.exists()&&!dir.mkdir())throw new IOException("无法暂存附件");
        for(int i=0;i<files.length();i++){
            String h=files.getJSONObject(i).getString("hash");if(!h.matches("[0-9a-f]{64}"))throw new IOException("附件摘要无效");
            try(Cursor c=db.rawQuery("SELECT 1 FROM media WHERE hash=? LIMIT 1",new String[]{h})){if(c.moveToFirst())continue;}
            requireFileNetwork(ctx,pref);
            File part=new File(dir,h);long pos=part.length(),size;
            String name=files.getJSONObject(i).optString("name");
            do{
                requireFileNetwork(ctx,pref);
                JSONObject block=rpc(pref,"/blob/get",new JSONObject().put("protocol",1).put("hash",h).put("offset",pos));
                size=block.getLong("size");
                byte[] bytes=android.util.Base64.decode(block.getString("data"),android.util.Base64.DEFAULT);
                if(size<0||size>268435456L||pos+bytes.length>size||bytes.length>65536||(pos<size&&bytes.length==0))throw new IOException("附件分块无效");
                if(dir.getUsableSpace()<size-pos+size+8388608L)throw new IOException("空间不足，已保留下载进度");
                try(FileOutputStream out=new FileOutputStream(part,true)){out.write(bytes);}
                pos+=bytes.length;
                int pct=size>0?(int)Math.min(100,(pos*100)/size):100;
                set(db,"transfer","下载 "+name+" · "+pos+" / "+size+" 字节");
                set(db,"transferPercent",Integer.toString(pct));
            }while(pos<size);
            db.beginTransaction();try(InputStream in=new FileInputStream(part)){
                if(!h.equals(Vault.ingest(db,in))){part.delete();throw new IOException("附件摘要错误，请重试");}
                db.setTransactionSuccessful();
            }finally{db.endTransaction();}
            part.delete();
        }
    }
    static JSONArray discoverEntries()throws Exception{
        JSONArray entries=new JSONArray();Set<String> seen=new HashSet<>();
        try(DatagramSocket sock=new DatagramSocket()){
            byte[] query="ZH-DISCOVER-1".getBytes("US-ASCII");
            sock.send(new DatagramPacket(query,query.length,InetAddress.getByName("239.255.83.17"),38464));
            long end=android.os.SystemClock.elapsedRealtime()+1600;
            while(android.os.SystemClock.elapsedRealtime()<end){
                sock.setSoTimeout((int)Math.max(1,end-android.os.SystemClock.elapsedRealtime()));byte[] raw=new byte[160];
                DatagramPacket res=new DatagramPacket(raw,raw.length);
                try{sock.receive(res);}catch(SocketTimeoutException done){break;}
                String value=new String(raw,0,res.getLength(),"US-ASCII").trim();
                String[] parts=value.split("\\s+");
                if(res.getAddress().isSiteLocalAddress()&&parts.length>=2&&"ZH1".equals(parts[0])&&parts[1].matches("[0-9]{1,5}")){
                    String host=res.getAddress().getHostAddress();int port=Integer.parseInt(parts[1]);
                    String label=host+":"+port;
                    if(seen.add(label)){
                        JSONObject item=new JSONObject().put("host",host).put("port",port).put("label",label);
                        if(parts.length>=3)item.put("library",parts[2]);
                        if(parts.length>=4)item.put("pinPrefix",parts[3]);
                        entries.put(item);
                    }
                }
            }
        }
        return entries;
    }
    static JSONArray discover()throws Exception{
        JSONArray raw=discoverEntries(),hosts=new JSONArray();
        for(int i=0;i<raw.length();i++)hosts.put(raw.getJSONObject(i).getString("label"));
        return hosts;
    }
    static boolean verifyAndRelocate(SQLiteDatabase db,SharedPreferences pref,String newHost,int newPort)throws Exception{
        String pin=pref.getString("pin",""),token=LanCredentials.token(pref),library=get(db,"library","");
        if(pin.isEmpty()||token.isEmpty()||library.isEmpty())return false;
        JSONObject reply=request(newHost,newPort,pin,"/ping",token,new JSONObject().put("protocol",1));
        if(reply.optInt("protocol")!=1||!reply.optBoolean("ok")||!library.equals(reply.optString("library")))return false;
        pref.edit().putString("host",newHost).putInt("port",newPort).commit();
        set(db,"lastReachable",Long.toString(System.currentTimeMillis()));
        return true;
    }
    static boolean rediscoverPeer(SQLiteDatabase db,SharedPreferences pref){
        if(!pref.getBoolean("autoReconnect",true))return false;
        String pin=pref.getString("pin",""),library=get(db,"library","");
        if(pin.isEmpty()||library.isEmpty())return false;
        String pinPrefix=pin.substring(0,Math.min(16,pin.length()));
        try{
            JSONArray candidates=discoverEntries();
            for(int i=0;i<candidates.length();i++){
                JSONObject c=candidates.getJSONObject(i);
                String cLib=c.optString("library",""),cPin=c.optString("pinPrefix","");
                if(!cLib.isEmpty()&&!cLib.equals(library))continue;
                if(!cPin.isEmpty()&&!cPin.equals(pinPrefix))continue;
                try{
                    if(verifyAndRelocate(db,pref,c.getString("host"),c.getInt("port"))){
                        set(db,"notice","已通过身份校验自动重连电脑（"+c.getString("host")+":"+c.getInt("port")+"）");
                        return true;
                    }
                }catch(Exception ignored){}
            }
        }catch(Exception ignored){}
        return false;
    }
    static JSONObject rpcWithReconnect(SQLiteDatabase db,SharedPreferences pref,String path,JSONObject body)throws Exception{
        try{
            JSONObject r=rpc(pref,path,body);
            set(db,"lastReachable",Long.toString(System.currentTimeMillis()));
            return r;
        }catch(AuthException|ProtocolException|LanCredentials.Locked fatal){
            throw fatal;
        }catch(Exception first){
            if(rediscoverPeer(db,pref)){
                JSONObject r=rpc(pref,path,body);
                set(db,"lastReachable",Long.toString(System.currentTimeMillis()));
                return r;
            }
            throw first;
        }
    }
    static synchronized JSONObject action(Context ctx,SQLiteDatabase db,JSONObject args)throws Exception{
        db.beginTransaction();try{install(db);LanObjects.install(db);ensureHistoryTable(db);db.setTransactionSuccessful();}finally{db.endTransaction();}
        String op=args.optString("op","status");SharedPreferences pref=ctx.getSharedPreferences("lan-peer-v1",Context.MODE_PRIVATE);
        if(op.equals("discover"))return new JSONObject().put("hosts",discover()).put("entries",discoverEntries());
        SharedPreferences identity=ctx.getSharedPreferences("lan-identity",Context.MODE_PRIVATE);
        boolean firstPair=get(db,"device","").isEmpty()&&!pref.contains("host")&&!LanCredentials.paired(pref);
        if(!op.equals("forgetLocal")){
            try{
                LanCredentials.migrate(pref,identity);
                if(!firstPair||identity.contains("key.sealed"))LanCredentials.identity(identity,false);
                if(pref.contains("host")&&op.equals("status"))LanCredentials.token(pref);
            }catch(LanCredentials.Locked|ClassCastException invalid){
                LanCredentials.Locked locked=new LanCredentials.Locked();
                if(!op.equals("status"))throw locked;
                return status(ctx,db,pref).put("notice",locked.getMessage()).put("auto",false)
                    .put("peerOnline",false).put("state",pref.contains("host")?"offline":"unpaired");
            }
        }
        if(op.equals("pair")){
            String[] v=args.getString("invite").trim().split("\\|",-1);
            if(v.length!=5||!v[0].equals("ZH1")||v[4].isEmpty())throw new IOException("请粘贴或扫描电脑显示的完整配对串");
            int port=Integer.parseInt(v[2]);
            if(pref.contains("host"))throw new IOException("请先解除当前配对");
            String proof=LanCredentials.identity(identity,firstPair);
            String model=(Build.MODEL!=null&&!Build.MODEL.trim().isEmpty())?Build.MODEL.trim():"Android 设备";
            String known=get(db,"library","");
            JSONObject requestBody=new JSONObject().put("protocol",1).put("code",v[4]).put("identity",proof).put("deviceName",model);
            // An old listener ignores unknown fields on /pair. Never let it rotate a
            // grant before a previously linked phone has verified its library.
            if(!known.isEmpty())requestBody.put("library",known);
            JSONObject result=request(v[1],port,v[3],known.isEmpty()?"/pair":"/pair/checked","",requestBody);
            if(result.optInt("protocol")!=1)throw new ProtocolException("同步协议版本不兼容，已拒绝配对");
            String library=result.getString("library");
            if(!known.isEmpty()&&!known.equals(library))throw new IOException("此测试资料库已绑定其他电脑资料库");
            String device=result.getString("device");
            if(!LanCredentials.bind(pref.edit(),v[3],device,result.getString("token"))
                .putString("host",v[1]).putInt("port",port).putString("pin",v[3]).putString("device",device)
                .putBoolean("auto",true).putBoolean("autoReconnect",true).putBoolean("wifiOnlyAttachments",true)
                .commit())throw new IOException("无法保存配对");
            set(db,"library",library);set(db,"device",device);set(db,"notice","");set(db,"lastReachable",Long.toString(System.currentTimeMillis()));
            recordHistory(db,true,"完成安全配对");
        }else if(op.equals("ping")){
            if(!LanCredentials.paired(pref))return status(ctx,db,pref);
            try{
                JSONObject r=rpcWithReconnect(db,pref,"/ping",new JSONObject().put("protocol",1));
                if(r.optInt("protocol")!=1||!r.optBoolean("ok"))throw new ProtocolException("同步协议不兼容");
                set(db,"lastReachable",Long.toString(System.currentTimeMillis()));
            }catch(AuthException|ProtocolException|LanCredentials.Locked fatal){
                throw fatal;
            }catch(Exception offline){
                set(db,"lastReachable","0");
            }
        }else if(op.equals("conflicts")){
            JSONObject req=new JSONObject(args.toString()).put("protocol",1);
            JSONObject res=rpcWithReconnect(db,pref,"/conflicts",req);
            if(!args.has("id")&&res.has("items"))set(db,"conflictCount",Integer.toString(res.getJSONArray("items").length()));
            return res;
        }else if(op.equals("forget")){
            if(!LanCredentials.paired(pref))throw new IOException("当前未配对");
            JSONObject revoked;
            try{revoked=rpcWithReconnect(db,pref,"/unpair",new JSONObject().put("protocol",1));}
            catch(Exception e){throw new IOException("未能撤销电脑端授权（电脑可能离线或已撤销）："+e.getMessage(),e);}
            if(!revoked.optBoolean("ok"))throw new IOException("电脑端撤销未完成，本机凭据尚未清除");
            if(!pref.edit().clear().commit())throw new IOException("本机凭据清理失败");
            set(db,"transfer","");set(db,"transferPercent","0");set(db,"lastReachable","0");set(db,"conflictCount","0");
            set(db,"notice","已撤销电脑端授权并清除本机配对凭据。");
            recordHistory(db,true,"已撤销两端配对");
            return status(ctx,db,pref).put("unpairMode","remote_and_local").put("remoteRevoked",true).put("localCleared",true);
        }else if(op.equals("forgetLocal")){
            if(!pref.edit().clear().commit())throw new IOException("本机凭据清理失败");
            set(db,"transfer","");set(db,"transferPercent","0");set(db,"lastReachable","0");set(db,"conflictCount","0");
            set(db,"notice","已仅清除本机配对凭据，本地资料已保留。若电脑端仍列有此设备，请在电脑同步中心手动撤销授权。");
            recordHistory(db,true,"已仅解除本机配对");
            return status(ctx,db,pref).put("unpairMode","local_only").put("remoteRevoked",false).put("localCleared",true);
        }else if(op.equals("auto")){
            pref.edit().putBoolean("auto",args.optBoolean("value",true)).commit();
        }else if(op.equals("settings")){
            SharedPreferences.Editor ed=pref.edit();
            if(args.has("auto"))ed.putBoolean("auto",args.optBoolean("auto",true));
            if(args.has("autoReconnect"))ed.putBoolean("autoReconnect",args.optBoolean("autoReconnect",true));
            if(args.has("wifiOnlyAttachments"))ed.putBoolean("wifiOnlyAttachments",args.optBoolean("wifiOnlyAttachments",true));
            if(!ed.commit())throw new IOException("无法保存同步偏好");
        }else if(op.equals("exchange")){
            if(!LanCredentials.paired(pref))throw new IOException("请先配对");
            String reason=args.optString("reason","manual");
            boolean success=false;
            String summary="同步未完成";
            int pushed=0,pulled=0;
            try{
                // Verify connectivity (and auto-rediscover if IP/port changed) before starting transfers
                rpcWithReconnect(db,pref,"/ping",new JSONObject().put("protocol",1));
                boolean caughtUp=false;
                for(int page=0;page<200;page++){
                    JSONObject req;db.beginTransaction();try{req=prepare(db);db.setTransactionSuccessful();}finally{db.endTransaction();}
                    if(req.has("push"))upload(ctx,db,pref,req.getJSONObject("push").getJSONObject("doc"));
                    JSONObject reply=rpc(pref,"/exchange",req);
                    JSONArray changes=reply.getJSONArray("changes");
                    for(int i=0;i<changes.length();i++)download(ctx,db,pref,changes.getJSONObject(i).getJSONObject("doc"));
                    db.beginTransaction();try{receive(db,req,reply);db.setTransactionSuccessful();}finally{db.endTransaction();}
                    if(req.has("push"))pushed++;
                    pulled+=changes.length();
                    if(!req.has("push")&&!reply.getBoolean("more")){caughtUp=true;break;}
                }
                if(!caughtUp)throw new IOException("笔记批次已保存，请继续同步");
                LanObjects.sync(ctx,db,pref);
                try{
                    JSONObject cl=rpc(pref,"/conflicts",new JSONObject().put("protocol",1));
                    if(cl.has("items"))set(db,"conflictCount",Integer.toString(cl.getJSONArray("items").length()));
                }catch(ProtocolException incompatible){throw incompatible;}
                if(!rpc(pref,"/finish",new JSONObject().put("protocol",1)).getBoolean("ok"))
                    throw new IOException("电脑尚未确认本轮同步");
                set(db,"transfer","");set(db,"transferPercent","0");
                long now=System.currentTimeMillis();
                set(db,"last",Long.toString(now));set(db,"lastReachable",Long.toString(now));
                success=true;
                String tag=reason.equals("manual")?"手动同步":"自动同步";
                summary=(pushed==0&&pulled==0)?(tag+"：已是最新"):(tag+"：上传 "+pushed+" 条，接收 "+pulled+" 条");
            }catch(WifiRequiredException deferred){
                summary=deferred.getMessage();
                set(db,"notice",summary);
                throw deferred;
            }catch(Exception err){
                summary="未完成："+err.getMessage();
                if(!(err instanceof AuthException)&&!(err instanceof ProtocolException))set(db,"lastReachable","0");
                throw err;
            }finally{
                recordHistory(db,success,summary);
            }
        }
        return status(ctx,db,pref);
    }
    static JSONObject status(Context ctx,SQLiteDatabase db,SharedPreferences pref)throws Exception{
        ensureHistoryTable(db);
        JSONArray history=new JSONArray();
        try(Cursor h=db.rawQuery("SELECT at,ok,summary FROM lan_history ORDER BY id DESC LIMIT 10",null)){
            while(h.moveToNext())history.put(new JSONObject().put("at",h.getLong(0)).put("ok",h.getInt(1)==1).put("summary",h.getString(2)));
        }
        String peer=pref.getString("host","");
        long lastReachable=Long.parseLong(get(db,"lastReachable","0"));
        boolean peerOnline=!peer.isEmpty()&&lastReachable>0&&lastReachable<=System.currentTimeMillis()&&(System.currentTimeMillis()-lastReachable)<=ONLINE_WINDOW_MS;
        int conflicts=Integer.parseInt(get(db,"conflictCount","0"));
        String state=peer.isEmpty()?"unpaired":(conflicts>0?"conflict":(peerOnline?"connected":"offline"));
        try(Cursor c=db.rawQuery("SELECT (SELECT count(*) FROM lan_queue)+(SELECT count(*) FROM obj_queue)",null)){c.moveToFirst();
            return new JSONObject()
                .put("history",history)
                .put("peer",peer)
                .put("port",pref.getInt("port",0))
                .put("lastReachable",lastReachable).put("peerOnline",peerOnline)
                .put("state",state)
                .put("auto",pref.getBoolean("auto",true))
                .put("autoReconnect",pref.getBoolean("autoReconnect",true))
                .put("wifiOnlyAttachments",pref.getBoolean("wifiOnlyAttachments",true))
                .put("onWifi",isOnWifi(ctx))
                .put("conflictCount",conflicts)
                .put("pending",c.getLong(0))
                .put("last",get(db,"last","0"))
                .put("transfer",get(db,"transfer",""))
                .put("transferPercent",Integer.parseInt(get(db,"transferPercent","0")))
                .put("notice",get(db,"notice",""));
        }
    }
}
