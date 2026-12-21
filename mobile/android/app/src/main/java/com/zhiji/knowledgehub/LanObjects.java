package com.zhiji.knowledgehub;

import android.content.Context;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import java.io.IOException;
import org.json.*;

final class LanObjects {
    static void install(SQLiteDatabase db){
        if(!LanSync.get(db,"objInstalled","").isEmpty())return;
        db.execSQL("CREATE TABLE obj_heads(uid TEXT PRIMARY KEY,rev INTEGER)");
        db.execSQL("CREATE TABLE obj_queue(n INTEGER PRIMARY KEY AUTOINCREMENT,op TEXT UNIQUE,uid TEXT,base INTEGER,source TEXT,doc TEXT)");
        for(String table:new String[]{"desk","history"}){
            String doc=table.equals("desk")?"NEW.doc":"''";
            for(String event:new String[]{"INSERT","UPDATE"})db.execSQL("CREATE TRIGGER obj_"+table+event+" AFTER "+event+" ON "+table+
                " WHEN "+(table.equals("desk")?"NEW.kind NOT IN ('remote','held') AND ":"")+"NOT EXISTS(SELECT 1 FROM lan_meta WHERE k='applying') BEGIN INSERT INTO obj_queue(op,uid,base,source,doc) VALUES("+
                LanSync.UUID_SQL+",NEW.id,CASE WHEN EXISTS(SELECT 1 FROM obj_queue WHERE uid=NEW.id) THEN -1 ELSE coalesce((SELECT rev FROM obj_heads WHERE uid=NEW.id),0) END,'"+table+"',"+doc+"); END");
        }
        db.execSQL("INSERT INTO obj_queue(op,uid,base,source,doc) SELECT "+LanSync.UUID_SQL+",id,0,'desk',doc FROM desk WHERE kind NOT IN ('remote','held')");
        db.execSQL("INSERT INTO obj_queue(op,uid,base,source,doc) SELECT "+LanSync.UUID_SQL+",id,0,'history','' FROM history");
        LanSync.set(db,"objInstalled","1");
    }
    static JSONObject prepare(SQLiteDatabase db)throws Exception{
        JSONObject req=new JSONObject().put("protocol",1).put("checkpoint",Long.parseLong(LanSync.get(db,"objCheckpoint","0")));
        try(Cursor c=db.rawQuery("SELECT n,op,uid,base,source,doc FROM obj_queue ORDER BY n LIMIT 1",null)){
            if(!c.moveToFirst())return req;
            String uid=c.getString(2);long base=c.getLong(3);
            if(base<0){
                try(Cursor h=db.rawQuery("SELECT rev FROM obj_heads WHERE uid=?",new String[]{uid})){base=h.moveToFirst()?h.getLong(0):0;}
                db.execSQL("UPDATE obj_queue SET base=? WHERE n=?",new Object[]{base,c.getLong(0)});
            }
            JSONObject d;
            if(c.getString(4).equals("desk")){
                d=new JSONObject(c.getString(5));
                d.remove("statisticsHeld"); // local projection status, never part of the wire object
            }
            else try(Cursor h=db.rawQuery("SELECT note,at,document FROM history WHERE id=?",new String[]{uid})){
                if(!h.moveToFirst())throw new IOException("历史版本不存在");
                d=new JSONObject().put("kind","history").put("id",uid).put("note",h.getString(0)).put("at",h.getLong(1)).put("document",new JSONObject(h.getString(2)));
            }
            return req.put("push",new JSONObject().put("op",c.getString(1)).put("base",base).put("doc",d));
        }
    }
    static void acknowledge(SQLiteDatabase db,JSONObject sent,JSONObject ack)throws Exception{
        if(!sent.getString("op").equals(ack.getString("op")))throw new IOException("实体确认无效");
        db.delete("obj_queue","op=?",new String[]{ack.getString("op")});
        db.execSQL("UPDATE obj_queue SET base=? WHERE n=(SELECT min(n) FROM obj_queue WHERE uid=? AND base=-1)",
                new Object[]{ack.getBoolean("conflict")?sent.getLong("base"):ack.getLong("seq"),sent.getJSONObject("doc").getString("id")});
        JSONObject sentDoc=sent.getJSONObject("doc");
        if("run".equals(sentDoc.optString("kind"))){
            JSONObject local=Desk.find(db,sentDoc.getString("id"));
            boolean held=ack.getBoolean("conflict");
            if("run".equals(local.optString("kind")) && held!=local.optBoolean("statisticsHeld")){
                if(held)local.put("statisticsHeld",true);
                else local.remove("statisticsHeld");
                // Called in the same guarded transaction as removal from obj_queue.
                Desk.put(db,local);
            }
        }
        if(ack.getBoolean("conflict"))LanSync.set(db,"notice","存在待处理的任务、回顾或计时冲突，两份修改均已保留。");
    }

    static void applyTimer(SQLiteDatabase db,JSONObject d,String owner,String device)throws Exception{
        // Do not echo executor snapshots back onto their live monotonic clock.
        // A reviewed decision is authoritative even when this phone submitted it.
        if(owner.equals(device) && !d.has("adjudicated"))return;
        try(Cursor c=db.rawQuery("SELECT 1 FROM desk WHERE id=? AND kind='active'",new String[]{d.getString("id")})){
            if(c.moveToFirst())return;
        }
        d.remove("statisticsHeld");
        if(d.getString("kind").equals("active"))d.put("kind","remote").put("owner",owner);
        Desk.put(db,d);
    }

    static void sync(Context ctx,SQLiteDatabase db,SharedPreferences pref)throws Exception{
        for(int page=0;page<200;page++){
            JSONObject req;db.beginTransaction();try{req=prepare(db);db.setTransactionSuccessful();}finally{db.endTransaction();}
            JSONObject sent=req.optJSONObject("push");
            if(sent!=null&&sent.getJSONObject("doc").has("document"))LanSync.upload(ctx,db,pref,sent.getJSONObject("doc").getJSONObject("document"));
            JSONObject reply=LanSync.rpc(pref,"/objects",req);if(reply.optInt("protocol")!=1)throw new IOException("不兼容的同步协议");JSONArray changes=reply.getJSONArray("changes");
            for(int j=0;j<changes.length();j++){
                JSONObject doc=changes.getJSONObject(j).getJSONObject("doc");if(doc.has("document"))LanSync.download(ctx,db,pref,doc.getJSONObject("document"));
            }
            db.beginTransaction();try{
                LanSync.set(db,"applying","1");
                if(sent!=null)acknowledge(db,sent,reply.getJSONObject("receipt"));
                long pos=req.getLong("checkpoint");
                for(int j=0;j<changes.length();j++){
                    JSONObject row=changes.getJSONObject(j),d=row.getJSONObject("doc");String id=d.getString("id"),k=d.getString("kind");
                    if(row.getLong("seq")<=pos)throw new IOException("实体检查点无效");pos=row.getLong("seq");
                    db.execSQL("INSERT OR REPLACE INTO obj_heads VALUES(?,?)",new Object[]{id,pos});
                    try(Cursor c=db.rawQuery("SELECT 1 FROM obj_queue WHERE uid=? LIMIT 1",new String[]{id})){if(c.moveToFirst())continue;}
                    if(k.equals("history")){
                        JSONObject n=d.getJSONObject("document");Vault.checkDocument(n);Vault.checkFiles(db,n);
                        db.execSQL("INSERT OR IGNORE INTO history VALUES(?,?,?,?)",new Object[]{id,d.getString("note"),d.getLong("at"),n.toString()});
                    }else if(k.equals("active")||k.equals("run")){
                        applyTimer(db,d,row.getString("owner"),pref.getString("device",""));
                    }else if(k.equals("task")||k.equals("review")||k.equals("handoff"))Desk.put(db,d);
                    else db.execSQL("INSERT OR REPLACE INTO lan_meta VALUES(?,?)",new Object[]{"shared/"+id,d.toString()});
                }
                LanSync.set(db,"objCheckpoint",Long.toString(pos));db.delete("lan_meta","k='applying'",null);db.setTransactionSuccessful();
            }finally{db.endTransaction();}
            if(sent==null&&!reply.getBoolean("more"))return;
        }
        throw new IOException("已保存本批进度，请继续同步");
    }
    static void saveLoose(SQLiteDatabase db,JSONObject doc)throws Exception{
        String id=java.util.UUID.fromString(doc.getString("id")).toString();
        JSONObject data=doc.getJSONObject("document");
        Vault.checkFiles(db,data);
        JSONArray files=data.getJSONArray("files");
        if(!"file".equals(doc.getString("kind"))||files.length()!=1||!id.equals(files.getJSONObject(0).getString("id")))throw new IOException("附件标识异常");
        String existing=LanSync.get(db,"shared/"+id,"");
        if(!existing.isEmpty()){
            if(!existing.equals(doc.toString()))throw new IOException("同一附件存在不同状态，请先同步");
            return;
        }
        LanSync.set(db,"shared/"+id,doc.toString());
        db.execSQL("INSERT INTO obj_queue(op,uid,base,source,doc) VALUES(?,?,0,'desk',?)",new Object[]{java.util.UUID.randomUUID().toString(),id,doc.toString()});
    }
    static JSONArray shared(SQLiteDatabase db)throws Exception{
        JSONArray out=new JSONArray();
        try(Cursor t=db.rawQuery("SELECT 1 FROM sqlite_master WHERE type='table' AND name='lan_meta'",null)){
            if(!t.moveToFirst())return out;
        }
        try(Cursor c=db.rawQuery("SELECT v FROM lan_meta WHERE k LIKE 'shared/%' ORDER BY k",null)){
            while(c.moveToNext())out.put(new JSONObject(c.getString(0)));
        }
        return out;
    }
}
