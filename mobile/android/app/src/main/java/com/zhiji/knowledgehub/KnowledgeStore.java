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
        helper = new SQLiteOpenHelper(getContext(), "knowledge.sqlite", null, 1) {
            public void onCreate(SQLiteDatabase db) {
                db.execSQL("CREATE TABLE notes(id TEXT PRIMARY KEY NOT NULL, document TEXT NOT NULL)");
                db.execSQL("CREATE TABLE meta(name TEXT PRIMARY KEY NOT NULL, value TEXT NOT NULL)");
            }
            public void onUpgrade(SQLiteDatabase db, int from, int to) {
                throw new IllegalStateException("缺少对应的数据库升级步骤");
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
                        String doc=n.toString();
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
}
