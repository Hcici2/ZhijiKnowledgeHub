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
    private SQLiteOpenHelper helper;
    @Override public void load() {
        helper = new SQLiteOpenHelper(getContext(), "knowledge.sqlite", null, 2) {
            public void onCreate(SQLiteDatabase db) {
                db.execSQL("CREATE TABLE notes(id TEXT PRIMARY KEY NOT NULL, document TEXT NOT NULL)");
                Vault.upgrade(db);
                db.execSQL("CREATE TABLE meta(name TEXT PRIMARY KEY NOT NULL, value TEXT NOT NULL)");
            }
            public void onUpgrade(SQLiteDatabase db, int from, int to) {
                if(from==1 && to==2) Vault.upgrade(db);
                else throw new IllegalStateException("缺少对应的数据库升级步骤");
            }
        };
    }
    private JSObject snapshot(SQLiteDatabase db) throws Exception {
        JSArray notes = new JSArray();
        try (Cursor c=db.rawQuery("SELECT document FROM notes ORDER BY id", null)) {
            while(c.moveToNext()) notes.put(new JSONObject(c.getString(0)));
        }
        JSObject result=new JSObject();
        result.put("notes",notes);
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
    @PluginMethod public void write(PluginCall call) {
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
            call.resolve(snapshot(db));
        } catch(Exception e){call.reject("资料写入失败："+e.getMessage(),e);}
    }
    @PluginMethod public void exportFile(PluginCall call){
        Intent intent=new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
            .setType("application/json").putExtra(Intent.EXTRA_TITLE,"知己笔记备份.json");
        startActivityForResult(call,intent,"fileChosen");
    }
    @ActivityCallback private void fileChosen(PluginCall call, ActivityResult result){
        if(call==null)return;
        if(result.getResultCode()!=Activity.RESULT_OK){call.reject("已取消导出");return;}
        try(OutputStream out=getContext().getContentResolver().openOutputStream(result.getData().getData(),"wt")){
            out.write(call.getString("text").getBytes(StandardCharsets.UTF_8));
        }catch(Exception e){call.reject("写入备份文件失败",e);return;}
        call.resolve();
    }
    @PluginMethod public void history(PluginCall call){
        try{JSObject r=new JSObject();r.put("rows",Vault.revisions(helper.getReadableDatabase(),call.getString("id")));call.resolve(r);}
        catch(Exception e){call.reject("历史读取失败",e);}
    }
    @PluginMethod public void openAttachment(PluginCall call){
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
        String op=call.getString("op");
        boolean save="backup".equals(op)||"saveFile".equals(op);
        if(!save && !"restore".equals(op) && !"attach".equals(op)){call.reject("不支持的操作");return;}
        Intent intent=new Intent(save?Intent.ACTION_CREATE_DOCUMENT:Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType("backup".equals(op)?"application/zip":"*/*");
        if(save)intent.putExtra(Intent.EXTRA_TITLE,"backup".equals(op)?"知己完整备份.zip":call.getString("name"));
        startActivityForResult(call,intent,"chosen");
    }
    @ActivityCallback private void chosen(PluginCall call,ActivityResult result){
        if(call==null)return;
        if(result.getResultCode()!=Activity.RESULT_OK||result.getData()==null){call.reject("已取消");return;}
        android.net.Uri uri=result.getData().getData();
        getBridge().execute(()->{
            SQLiteDatabase db=helper.getWritableDatabase();String op=call.getString("op");
            try{
                String recovered="";
                db.beginTransaction();
                try {
                    if("backup".equals(op)||"saveFile".equals(op)){
                        try(OutputStream out=getContext().getContentResolver().openOutputStream(uri,"wt")){
                            if("backup".equals(op))Vault.exportAll(db,out,call.getString("draft",""));
                            else Vault.stream(db,call.getString("hash"),out);
                        }
                    }else try(InputStream in=getContext().getContentResolver().openInputStream(uri)){
                        if("restore".equals(op)){
                            recovered=Vault.restore(db,in);
                            String currentDraft=call.getString("draft","");
                            if(!recovered.isEmpty()){
                                JSONObject candidate=new JSONObject(recovered);
                                if(!candidate.has("id")||!(candidate.get("body") instanceof String))throw new IOException("草稿无效");
                                if(!currentDraft.isEmpty()&&!currentDraft.equals(recovered))throw new IOException("本机草稿与备份冲突，请先保存草稿");
                                db.execSQL("INSERT OR REPLACE INTO meta VALUES('recoveredDraft',?)",new Object[]{recovered});
                            }
                        }else{
                            String id=call.getString("id"),old=Vault.previous(db,id);
                            if(old==null)throw new IOException("请先保存笔记");
                            String name="附件";
                            try(Cursor c=getContext().getContentResolver().query(uri,new String[]{"_display_name"},null,null,null)){
                                if(c!=null && c.moveToFirst() && !c.isNull(0))name=c.getString(0);
                            }
                            JSONObject n=new JSONObject(old);
                            JSONArray files=n.optJSONArray("files");if(files==null)files=new JSONArray();
                            String hash=Vault.ingest(db,in);
                            files.put(new JSONObject().put("hash",hash).put("name",name).put("id",UUID.randomUUID().toString()));
                            Vault.remember(db,id,old);
                            n.put("files",files).put("updated",System.currentTimeMillis());
                            db.execSQL("UPDATE notes SET document=? WHERE id=?",new Object[]{n.toString(),id});
                        }
                    }
                    db.setTransactionSuccessful();
                }finally{db.endTransaction();}
                JSObject r=snapshot(db);r.put("draft",recovered);call.resolve(r);
            }catch(Exception e){call.reject("操作未完成："+e.getMessage(),e);}
        });
    }
    @PluginMethod public void draftReceived(PluginCall call){
        helper.getWritableDatabase().delete("meta","name='recoveredDraft' AND value=?",new String[]{call.getString("draft","")});call.resolve();
    }
    @PluginMethod public void lockSetting(PluginCall call){
        MainActivity a=(MainActivity)getActivity();
        if(call.getData().has("enabled"))a.runOnUiThread(()->a.changeProtection(call));
        else{JSObject r=new JSObject();r.put("enabled",a.protectedLibrary());call.resolve(r);}
    }
}
