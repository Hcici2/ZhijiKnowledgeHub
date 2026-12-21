package com.zhiji.knowledgehub;

import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import java.io.*;
import org.json.JSONObject;

final class AccountClient {
    private static JSONObject error(String code)throws Exception {
        return new JSONObject().put("error",code);
    }
    static JSONObject run(Context ctx,JSONObject request)throws Exception{
        JSONObject cfg;
        try(InputStream in=ctx.getAssets().open("account-endpoint.json")){
            cfg=new JSONObject(new java.util.Scanner(in,"UTF-8").useDelimiter("\\A").next());
        }catch(FileNotFoundException e){return error("disabled");}
        String op=request.getString("op"),host=cfg.getString("host"),pin=cfg.getString("pin");
        int port=cfg.getInt("port");
        JSONObject body=request.optJSONObject("payload");
        if(body==null)body=new JSONObject();
        body.put("protocol",1);
        String uid,secret;
        JSONObject login=null;
        if(op.equals("login")){
            login=LanSync.request(host,port,pin,"/login","",body);
            if(login.has("error"))return login;
        }
        try(SQLiteDatabase db=ctx.openOrCreateDatabase("account-lab.sqlite",Context.MODE_PRIVATE,null)){
            db.beginTransaction();
            try{
                db.execSQL("CREATE TABLE IF NOT EXISTS session(id INTEGER PRIMARY KEY,uid TEXT,name TEXT,secret TEXT)");
                db.execSQL("CREATE TABLE IF NOT EXISTS books(uid TEXT PRIMARY KEY,rev INTEGER,content TEXT)");
                if(login!=null){
                    String id=login.getString("uid");
                    db.execSQL("INSERT INTO session VALUES(1,?,?,?)",new Object[]{id,login.getString("name"),LanCredentials.seal("account/"+id,login.getString("token"),true)});
                }
                String name;
                try(Cursor c=db.rawQuery("SELECT uid,name,secret FROM session WHERE id=1",null)){
                    if(!c.moveToFirst())return op.equals("load")?new JSONObject():error("auth");
                    uid=c.getString(0);name=c.getString(1);secret=c.getString(2);
                }
                if(op.equals("load")||login!=null){
                    JSONObject state=new JSONObject().put("uid",uid).put("name",name).put("rev",0).put("book",new JSONObject());
                    try(Cursor c=db.rawQuery("SELECT rev,content FROM books WHERE uid=?",new String[]{uid})){
                        if(c.moveToFirst())state.put("rev",c.getInt(0)).put("book",new JSONObject(c.getString(1)));
                    }
                    db.setTransactionSuccessful();
                    return state;
                }
                if(!uid.equals(request.getString("uid")))return error("auth");
                if(op.equals("store")){
                    int rev=request.getInt("rev");
                    try(Cursor c=db.rawQuery("SELECT rev FROM books WHERE uid=?",new String[]{uid})){
                        if((c.moveToFirst()?c.getInt(0):0)!=rev)return error("stale");
                    }
                    db.execSQL("INSERT OR REPLACE INTO books VALUES(?,?,?)",new Object[]{uid,rev+1,request.getJSONObject("book").toString()});
                    db.setTransactionSuccessful();
                    return new JSONObject().put("rev",rev+1);
                }
                if(op.equals("logout"))db.execSQL("DELETE FROM session WHERE id=1");
                db.setTransactionSuccessful();
            }finally{db.endTransaction();}
        }
        if(!op.equals("exchange")&&!op.equals("wait")&&!op.equals("logout"))return error("invalid");
        try{return LanSync.request(host,port,pin,"/"+op,LanCredentials.open("account/"+uid,secret),body);}
        catch(Exception e){if(op.equals("logout"))return new JSONObject();throw e;}
    }
}
