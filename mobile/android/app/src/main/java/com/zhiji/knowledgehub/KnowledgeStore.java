package com.zhiji.knowledgehub;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;
import android.util.AtomicFile;
import androidx.activity.result.ActivityResult;
import com.getcapacitor.*;
import com.getcapacitor.annotation.ActivityCallback;
import com.getcapacitor.annotation.CapacitorPlugin;
import org.json.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;

@CapacitorPlugin(name="KnowledgeStore")
public class KnowledgeStore extends Plugin {
    volatile SQLiteOpenHelper helper;
    volatile String accountId="";
    synchronized void selectWorkspace(String uid)throws Exception{
        SQLiteOpenHelper selected=Desk.database(getContext());
        if(!uid.isEmpty()){
            SQLiteDatabase db=selected.getWritableDatabase();
            if(!db.getPath().endsWith("/profile-"+uid+".sqlite"))throw new SecurityException();
            db.beginTransaction();
            try{
                db.execSQL("INSERT OR IGNORE INTO meta VALUES('migration','1')");
                LanSync.install(db);
                LanObjects.install(db);
                db.setTransactionSuccessful();
            }finally{db.endTransaction();}
        }
        SQLiteOpenHelper previous=helper;
        helper=selected;accountId=uid;
        previous.close();
    }
    @PluginMethod public void workspace(PluginCall call){
        ((MainActivity)getActivity()).readWhenUnlocked(()->accountPool.execute(()->{
            if(!allowed(call))return;
            try{
                JSONObject reply=new WorkspaceClient(getContext()).request(call.getData(),this);
                if(allowed(call))call.resolve(new JSObject(reply.toString()));
            }catch(SecurityException denied){JSObject r=new JSObject();r.put("error","auth");call.resolve(r);}
            catch(Exception e){call.reject("账号服务或本机资料暂不可用");}
        }));
    }
    private static final java.util.concurrent.ExecutorService accountPool=java.util.concurrent.Executors.newFixedThreadPool(4);
    @PluginMethod public void account(PluginCall call){
        if(!allowed(call))return;
        accountPool.execute(()->{
            try{
                JSONObject result=AccountClient.run(getContext(),call.getData());
                if(allowed(call))call.resolve(new JSObject(result.toString()));
            }catch(Exception e){call.reject("账号服务或本机资料不可用");}
        });
    }
    private android.net.ConnectivityManager.NetworkCallback netCallback;
    @Override public void load() {
        helper=Desk.database(getContext());
        // Clear private staging files left by a killed export/restore process.
        File stage=new File(getContext().getCacheDir(),"vault-staging");
        if(!stage.isDirectory())stage.mkdir();
        File[] leftovers=stage.listFiles();if(leftovers!=null)for(File f:leftovers)if(f.isFile())f.delete();
        registerNetworkObserver();
    }
    private void registerNetworkObserver(){
        try{
            android.net.ConnectivityManager cm=(android.net.ConnectivityManager)getContext().getSystemService(Context.CONNECTIVITY_SERVICE);
            if(cm==null)return;
            netCallback=new android.net.ConnectivityManager.NetworkCallback(){
                @Override public void onAvailable(android.net.Network network){
                    JSObject ev=new JSObject();ev.put("reason","network");ev.put("wifi",LanSync.isOnWifi(getContext()));
                    notifyListeners("lanTrigger",ev);
                }
                @Override public void onCapabilitiesChanged(android.net.Network network,android.net.NetworkCapabilities caps){
                    if(caps.hasTransport(android.net.NetworkCapabilities.TRANSPORT_WIFI)){
                        JSObject ev=new JSObject();ev.put("reason","wifi");ev.put("wifi",true);
                        notifyListeners("lanTrigger",ev);
                    }
                }
            };
            cm.registerDefaultNetworkCallback(netCallback);
        }catch(Exception ignored){}
    }
    @Override protected void handleOnResume(){
        super.handleOnResume();
        JSObject ev=new JSObject();ev.put("reason","foreground");ev.put("wifi",LanSync.isOnWifi(getContext()));
        notifyListeners("lanTrigger",ev);
    }
    @Override protected void handleOnDestroy(){
        if(netCallback!=null){
            try{
                android.net.ConnectivityManager cm=(android.net.ConnectivityManager)getContext().getSystemService(Context.CONNECTIVITY_SERVICE);
                if(cm!=null)cm.unregisterNetworkCallback(netCallback);
            }catch(Exception ignored){}
            netCallback=null;
        }
        super.handleOnDestroy();
    }
    private boolean allowed(PluginCall call){
        if(getActivity() instanceof MainActivity && ((MainActivity)getActivity()).accessible())return true;
        call.reject("知己已锁定，请先解锁再重试");
        return false;
    }
    private final java.util.concurrent.ExecutorService syncWorker=java.util.concurrent.Executors.newSingleThreadExecutor();
    @PluginMethod public void lan(PluginCall call){
        if(!accountId.isEmpty()||!WorkspaceClient.database(getContext()).equals("knowledge.sqlite")){call.reject("账号资料库禁用配对同步");return;}
        if(!allowed(call))return;
        syncWorker.execute(()->{try{
            if(!allowed(call))return;
            if(!accountId.isEmpty()){call.reject("请重新打开本机资料库");return;}
            LanSync.progress.set((label,percent)->{
                JSObject event=new JSObject();
                event.put("reason","progress");event.put("transfer",label);event.put("transferPercent",percent);
                notifyListeners("lanTrigger",event);
            });
            call.resolve(new JSObject(LanSync.action(getContext(),helper.getWritableDatabase(),call.getData()).toString()));}
            catch(Exception e){call.reject("局域网同步未完成："+e.getMessage(),e);}finally{LanSync.progress.remove();}});
    }
    @PluginMethod public void desk(PluginCall call){
        if(!allowed(call))return;
        try{call.resolve(new JSObject(DeskAlarm.process(getContext(),helper.getWritableDatabase(),call.getString("op","read"),call.getData()).toString()));}
        catch(Exception e){call.reject("任务操作未完成："+e.getMessage(),e);}
    }
    @PluginMethod public void collectUnused(PluginCall call){
        if(!allowed(call))return;
        SQLiteDatabase db=helper.getWritableDatabase();db.beginTransaction();
        try{JSObject r=new JSObject();r.put("count",Vault.collectUnused(db));db.setTransactionSuccessful();call.resolve(r);}
        catch(Exception e){call.reject("无法清理，请检查资料完整性",e);}finally{db.endTransaction();}
    }
    @PluginMethod public void reminders(PluginCall call){
        if(!allowed(call))return;
        if(android.os.Build.VERSION.SDK_INT>=33 && !DeskAlarm.allowed(getContext()))
            getActivity().runOnUiThread(()->getActivity().requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"},718));
        call.resolve();
    }
    @PluginMethod public void page(PluginCall call) {
        if(!allowed(call))return;
        if(accountId.isEmpty() || !accountId.equals(call.getString("uid"))){call.reject("请重新打开资料库");return;}
        SQLiteDatabase db=helper.getReadableDatabase();
        long since=call.getData().optLong("since",-1L);
        try{
            JSArray rows=new JSArray();
            String wanted=call.getString("single","");
            if(!wanted.isEmpty()){
                String raw=Vault.previous(db,wanted);
                if(raw==null)throw new IOException("笔记已变化");
                JSObject result=new JSObject();result.put("note",new JSONObject(raw));call.resolve(result);return;
            }
            String last=call.getString("after","");
            String query=since<0?"SELECT id,document FROM notes WHERE id>? ORDER BY id LIMIT 64":
                "SELECT n.id,n.document FROM lan_heads h JOIN notes n ON n.id=h.uid WHERE h.rev>? AND h.uid>? ORDER BY h.uid LIMIT 64";
            try(Cursor c=db.rawQuery(query,since<0?new String[]{last}:new String[]{Long.toString(since),last})){
                while(c.moveToNext()){last=c.getString(0);rows.put(new JSONObject(c.getString(1)));}
            }
            JSObject result=new JSObject();
            result.put("after",last);result.put("notes",rows);
            call.resolve(result);
        }catch(Exception error){call.reject("读取账号笔记失败");}
    }
    private JSObject snapshot(SQLiteDatabase db) throws Exception {
        JSArray notes = new JSArray();
        if(accountId.isEmpty())try (Cursor c=db.rawQuery("SELECT document FROM notes ORDER BY id", null)) {
            while(c.moveToNext()) notes.put(new JSONObject(c.getString(0)));
        }
        JSObject result=new JSObject();
        result.put("notes",notes);
        if(!accountId.isEmpty())result.put("checkpoint",Long.parseLong(LanSync.get(db,"checkpoint","0")));
        result.put("shared",new JSArray(LanObjects.shared(db).toString()));
        try(Cursor c=db.rawQuery("SELECT value FROM meta WHERE name='recoveredDraft'",null)){if(c.moveToFirst())result.put("draft",c.getString(0));}
        try(Cursor c=db.rawQuery("SELECT value FROM meta WHERE name='migration'",null)){
            result.put("migrated",c.moveToFirst());
        }
        PackageInfo info=getContext().getPackageManager().getPackageInfo(getContext().getPackageName(),0);
        result.put("version",info.versionName);
        result.put("build",info.versionCode);
        return result;
    }
    @PluginMethod public void read(PluginCall call) {
        MainActivity ui=(MainActivity)getActivity();
        if(!ui.accessible()){
            ui.readWhenUnlocked(()->getBridge().execute(()->readUnlocked(call)));
            return;
        }
        readUnlocked(call);
    }
    private void readUnlocked(PluginCall call){
        if(!allowed(call))return;
        try {call.resolve(snapshot(helper.getReadableDatabase()));}
        catch(Exception e){call.reject("读取资料库失败",e);}
    }
    private void preserve(String raw) throws Exception {
        AtomicFile file=new AtomicFile(new File(getContext().getFilesDir(),"indexeddb-before-migration.json"));
        byte[] data=raw.getBytes(StandardCharsets.UTF_8);
        if(!file.getBaseFile().exists()){
            FileOutputStream stream=file.startWrite();
            try{stream.write(data);file.finishWrite(stream);}
            catch(IOException e){file.failWrite(stream);throw e;}
        }
        if(!Arrays.equals(file.readFully(),data)) throw new IOException("迁移来源与已有备份不同，已停止");
    }
    // JSON object order can change across the WebView bridge. Compare the entire
    // accepted document, including file order and same-millisecond edits.
    private static boolean sameDocument(Object a,Object b) throws JSONException {
        if(a instanceof JSONObject && b instanceof JSONObject){
            JSONObject x=(JSONObject)a,y=(JSONObject)b;
            if(x.length()!=y.length())return false;
            for(Iterator<String> it=x.keys(); it.hasNext();){
                String key=it.next();
                if(!y.has(key)||!sameDocument(x.get(key),y.get(key)))return false;
            }
            return true;
        }
        if(a instanceof JSONArray && b instanceof JSONArray){
            JSONArray x=(JSONArray)a,y=(JSONArray)b;
            if(x.length()!=y.length())return false;
            for(int i=0;i<x.length();i++)if(!sameDocument(x.get(i),y.get(i)))return false;
            return true;
        }
        if(a instanceof Number && b instanceof Number)
            return new java.math.BigDecimal(a.toString()).compareTo(new java.math.BigDecimal(b.toString()))==0;
        return Objects.equals(a,b);
    }

    private static void checkExpected(JSONObject args,int index,int count,String old) throws Exception {
        if(!args.has("expectedNote")&&!args.has("expectedNotes"))return;
        Object expected;
        if(args.has("expectedNotes")){
            JSONArray list=args.getJSONArray("expectedNotes");
            if(list.length()!=count||args.has("expectedNote"))throw new IOException("笔记基线数量不符");
            expected=list.get(index);
        }else{
            if(count!=1)throw new IOException("批量保存缺少基线");
            expected=args.get("expectedNote");
        }
        if(!sameDocument(expected,old==null?JSONObject.NULL:new JSONObject(old)))
            throw new IOException("笔记已更新，请保留草稿并比较最新内容");
    }
    @PluginMethod public void write(PluginCall call) {
        if(!allowed(call))return;
        try {
            SQLiteDatabase db=helper.getWritableDatabase();
            JSONArray rows=call.getArray("notes");
            boolean migrate=call.getBoolean("migrate",false);
            db.beginTransaction();
            try {
                boolean done;
                try(Cursor c=db.rawQuery("SELECT 1 FROM meta WHERE name='migration'",null)){done=c.moveToFirst();}
                if(!migrate || !done){
                    if(migrate) preserve(call.getString("backup"));
                    Set<String> ids=new HashSet<>();
                    for(int i=0;i<rows.length();i++){
                        JSONObject n=rows.getJSONObject(i);
                        String id=n.getString("id");
                        if(!UUID.fromString(id).toString().equalsIgnoreCase(id)|| !ids.add(id))
                            throw new IllegalArgumentException("笔记标识无效或重复");
                        for(String key:new String[]{"title","body","category","tags"})
                            if(!(n.get(key) instanceof String)) throw new IllegalArgumentException("笔记字段无效");
                        if(n.getLong("updated")<0 || n.getLong("created")<0) throw new IllegalArgumentException("笔记日期无效");
                        Vault.checkDocument(n);
                        Vault.checkFiles(db,n);
                        String doc=n.toString(), old=Vault.previous(db,id);
                        if(!migrate)checkExpected(call.getData(),i,rows.length(),old);
                        if(!migrate && old!=null && !old.equals(doc))Vault.remember(db,id,old);
                        db.execSQL(migrate?"INSERT INTO notes VALUES(?,?)":"INSERT OR REPLACE INTO notes VALUES(?,?)",new Object[]{id,doc});
                        if(migrate) try(Cursor c=db.rawQuery("SELECT document FROM notes WHERE id=?",new String[]{id})){
                            if(!c.moveToFirst() || !doc.equals(c.getString(0))) throw new IOException("迁移回读失败");
                        }
                    }
                    if(migrate){
                        try(Cursor c=db.rawQuery("SELECT COUNT(*) FROM notes",null)){
                            c.moveToFirst();if(c.getLong(0)!=rows.length())throw new IOException("迁移数量不一致");
                        }
                        db.execSQL("INSERT INTO meta VALUES('migration','1')");
                    }
                }
                db.setTransactionSuccessful();
            } finally {db.endTransaction();}
            if(accountId.isEmpty())call.resolve(snapshot(db));
            else {
                JSObject result=new JSObject();
                result.put("changed",rows);
                call.resolve(result);
            }
        } catch(Exception e){call.reject("资料写入失败："+e.getMessage(),e);}
    }
    @PluginMethod public void exportFile(PluginCall call){
        if(!allowed(call))return;
        Intent intent=new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
            .setType("application/json").putExtra(Intent.EXTRA_TITLE,"知己笔记备份.json");
        startActivityForResult(call,intent,"fileChosen");
    }
    @ActivityCallback private void fileChosen(PluginCall call, ActivityResult result){
        if(call==null)return;
        if(result.getResultCode()!=Activity.RESULT_OK){call.reject("已取消导出");return;}
        ((MainActivity)getActivity()).whenAccessible(()->getBridge().execute(()->{
        if(!allowed(call))return;
        try(OutputStream out=getContext().getContentResolver().openOutputStream(result.getData().getData(),"wt")){
            out.write(call.getString("text").getBytes(StandardCharsets.UTF_8));
        }catch(Exception e){call.reject("写入备份文件失败",e);return;}
        call.resolve();
        }),()->call.reject("已取消身份验证，文件未写入"));
    }
    @PluginMethod public void history(PluginCall call){
        if(!allowed(call))return;
        try{JSObject r=new JSObject();r.put("rows",Vault.revisions(helper.getReadableDatabase(),call.getString("id")));call.resolve(r);}
        catch(Exception e){call.reject("历史读取失败",e);}
    }
    @PluginMethod public void openAttachment(PluginCall call){
        if(!allowed(call))return;
        try{
            String hash=call.getString("hash","");
            if(!hash.matches("[0-9a-f]{64}"))throw new IOException("附件标识无效");
            String ext=android.webkit.MimeTypeMap.getFileExtensionFromUrl(call.getString("name","").replace(" ","_"));
            if(!ext.matches("[A-Za-z0-9]{1,12}"))ext="bin";
            File dir=new File(getContext().getCacheDir(),"view-attachments");
            if(!dir.isDirectory()&&!dir.mkdirs())throw new IOException("无法准备临时文件");
            File file=new File(dir,hash+"."+ext);
            try(OutputStream out=new FileOutputStream(file)){Vault.stream(helper.getReadableDatabase(),hash,out);}
            android.net.Uri uri=androidx.core.content.FileProvider.getUriForFile(getContext(),getContext().getPackageName()+".fileprovider",file);
            String mime=android.webkit.MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext.toLowerCase(Locale.ROOT));
            Intent view=new Intent(Intent.ACTION_VIEW).setDataAndType(uri,mime==null?"application/octet-stream":mime).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
            getActivity().startActivity(Intent.createChooser(view,"打开附件"));call.resolve();
        }catch(Exception e){call.reject("无法打开附件，可选择导出："+e.getMessage(),e);}
    }
    @PluginMethod public void choose(PluginCall call){
        if(!allowed(call))return;
        String op=call.getString("op");
        boolean save="backup".equals(op)||"saveFile".equals(op);
        if(!save && !"restore".equals(op) && !"attach".equals(op) && !("loose".equals(op)&&!accountId.isEmpty())){call.reject("不支持的操作");return;}
        Intent intent=new Intent(save?Intent.ACTION_CREATE_DOCUMENT:Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE);
        boolean encrypted=!call.getString("password","").isEmpty();
        intent.setType("backup".equals(op)&&!encrypted?"application/zip":"*/*");
        if(save)intent.putExtra(Intent.EXTRA_TITLE,"backup".equals(op)?(encrypted?"知己加密备份.zhbk":"知己完整备份.zip"):call.getString("name"));
        startActivityForResult(call,intent,"chosen");
    }
    @ActivityCallback private void chosen(PluginCall call,ActivityResult result){
        if(call==null)return;
        if(result.getResultCode()!=Activity.RESULT_OK||result.getData()==null){call.reject("已取消");return;}
        android.net.Uri uri=result.getData().getData();
        ((MainActivity)getActivity()).whenAccessible(()->getBridge().execute(()->{
            if(!allowed(call))return;
            SQLiteDatabase db=helper.getWritableDatabase();String op=call.getString("op");
            try{
                String recovered="";
                db.beginTransaction();
                try {
                    if("backup".equals(op)||"saveFile".equals(op)){
                        try(OutputStream out=getContext().getContentResolver().openOutputStream(uri,"wt")){
                            if("backup".equals(op)){
                                String pass=call.getString("password","");
                                if(pass.isEmpty())Vault.exportAll(db,out,call.getString("draft",""));
                                else{
                                    File tmp=File.createTempFile("backup-", ".tmp",new File(getContext().getCacheDir(),"vault-staging"));
                                    try{try(OutputStream staging=new FileOutputStream(tmp)){Vault.exportAll(db,staging,call.getString("draft",""));}
                                        SealedBackup.encrypt(tmp,out,pass);
                                    }finally{tmp.delete();}
                                }
                            }
                            else Vault.stream(db,call.getString("hash"),out);
                        }
                    }else try(InputStream in=getContext().getContentResolver().openInputStream(uri)){
                        if("restore".equals(op)){
                            String pass=call.getString("password","");
                            {
                                File tmp=File.createTempFile("restore-", ".tmp",new File(getContext().getCacheDir(),"vault-staging"));
                                try{if(pass.isEmpty())Vault.stage(in,tmp);else SealedBackup.decrypt(in,tmp,pass);Vault.preflight(db,tmp);try(InputStream plain=new FileInputStream(tmp)){recovered=Vault.restore(db,plain);}}
                                finally{tmp.delete();}
                            }
                            String currentDraft=call.getString("draft","");
                            if(!recovered.isEmpty()){
                                JSONObject candidate=new JSONObject(recovered);
                                if(!candidate.has("id")||!(candidate.get("body") instanceof String))throw new IOException("草稿无效");
                                if(!currentDraft.isEmpty()&&!currentDraft.equals(recovered))throw new IOException("本机草稿与备份冲突，请先保存草稿");
                                db.execSQL("INSERT OR REPLACE INTO meta VALUES('recoveredDraft',?)",new Object[]{recovered});
                            }
                        }else{
                            boolean loose="loose".equals(op);
                            if(loose&&(accountId.isEmpty()||!accountId.equals(call.getString("uid"))))throw new IOException("账号已切换");
                            String id=call.getString("id"),old=loose?"{}":Vault.previous(db,id);
                            if(old==null)throw new IOException("请先保存笔记");
                            String name="附件";
                            try(Cursor c=getContext().getContentResolver().query(uri,new String[]{"_display_name"},null,null,null)){
                                if(c!=null && c.moveToFirst() && !c.isNull(0))name=c.getString(0);
                            }
                            JSONObject n=new JSONObject(old);
                            JSONArray files=n.optJSONArray("files");if(files==null)files=new JSONArray();
                            String hash=Vault.ingest(db,in);
                            files.put(new JSONObject().put("hash",hash).put("name",name).put("id",UUID.randomUUID().toString()));
                            if(loose){
                                if(name.length()>255||name.isEmpty()||name.contains("/")||name.contains("\\")||name.contains(":"))throw new IOException("请更换文件名");
                                LanObjects.saveLoose(db,new JSONObject().put("id",files.getJSONObject(0).getString("id")).put("kind","file")
                                    .put("document",n.put("files",files)).put("deleted",false).put("linked",false));
                            }else{
                            Vault.remember(db,id,old);
                            n.put("files",files).put("updated",System.currentTimeMillis());
                            db.execSQL("UPDATE notes SET document=? WHERE id=?",new Object[]{n.toString(),id});
                            }
                        }
                    }
                    db.setTransactionSuccessful();
                }finally{db.endTransaction();}
                JSObject r=snapshot(db);r.put("draft",recovered);call.resolve(r);
            }catch(Exception e){call.reject("操作未完成："+e.getMessage(),e);}
        }),()->call.reject("已取消身份验证，文件操作未执行"));
    }
    @PluginMethod public void draftReceived(PluginCall call){
        if(!allowed(call))return;
        helper.getWritableDatabase().delete("meta","name='recoveredDraft' AND value=?",new String[]{call.getString("draft","")});call.resolve();
    }
    @PluginMethod public void lockSetting(PluginCall call){
        MainActivity a=(MainActivity)getActivity();
        if(call.getData().has("enabled"))a.runOnUiThread(()->a.changeProtection(call));
        else{JSObject r=new JSObject();r.put("enabled",a.protectedLibrary());call.resolve(r);}
    }
}
