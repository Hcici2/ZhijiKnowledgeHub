package com.zhiji.knowledgehub;

import android.content.*;
import android.database.sqlite.*;
import java.io.*;
import java.util.UUID;
import org.json.*;

/** Each account has its own real Desk/Vault schema and durable journal. */
final class WorkspaceClient {
    static final ThreadLocal<WorkspaceClient> transfer=new ThreadLocal<>();
    final Context context;
    final SharedPreferences session;
    final JSONObject cfg;
    final String uid,device;
    WorkspaceClient(Context context)throws Exception{
        this.context=context;
        try(InputStream in=context.getAssets().open("account-endpoint.json")){
            cfg=new JSONObject(new java.util.Scanner(in,"UTF-8").useDelimiter("\\A").next());
        }
        File address=new File(context.getFilesDir(),"account-address.json");
        if(address.isFile()){
            try(java.util.Scanner input=new java.util.Scanner(address,"UTF-8")){
                JSONObject target=new JSONObject(input.useDelimiter("\\A").next());
                cfg.put("host",target.getString("host")).put("port",target.getInt("port"));
            }
        }
        session=context.getSharedPreferences("workspace-v3",0);
        uid=session.getString("uid","");
        device=session.getString("device","");
    }
    static String database(Context ctx){
        String uid=ctx.getSharedPreferences("workspace-v3",0).getString("uid","");
        return uid.isEmpty()?"knowledge.sqlite":"profile-"+UUID.fromString(uid)+".sqlite";
    }
    static JSONObject error(String code)throws Exception{return new JSONObject().put("error",code);}
    JSONObject post(String path,String token,JSONObject body)throws Exception{
        return LanSync.request(cfg.getString("host"),cfg.getInt("port"),cfg.getString("pin"),path,token,body.put("protocol",1));
    }
    JSONObject rpc(String path,JSONObject body)throws Exception{
        if(uid.isEmpty()||!device.equals(session.getString("device","")))throw new SecurityException();
        String token=LanCredentials.open("v3/"+uid+"/"+device,session.getString("credential",""));
        JSONObject reply=post(path,token,body);
        if(reply.has("error")){
            if("auth".equals(reply.optString("error")))throw new SecurityException();
            throw new IOException("账号服务拒绝了此变更");
        }
        return reply;
    }
    JSONObject request(JSONObject data,KnowledgeStore plugin)throws Exception{
        String op=data.getString("op");
        JSONObject body=data.optJSONObject("payload");
        if(body==null)body=new JSONObject();
        if("login".equals(op)){
            if(!uid.isEmpty())return error("active");
            SharedPreferences install=context.getSharedPreferences("account-install",0);
            String sealed=install.getString("proof",null);
            if(sealed==null){
                byte[] bytes=new byte[32];new java.security.SecureRandom().nextBytes(bytes);
                sealed=LanCredentials.seal("account-install",Vault.hex(bytes),true);
                if(!install.edit().putString("proof",sealed).commit())throw new IOException();
            }
            JSONObject login=post("/login","",body.put("platform","Android").put("installation",LanCredentials.open("account-install",sealed)));
            if(login.has("error"))return login;
            String id=UUID.fromString(login.getString("uid")).toString(),dev=login.getString("device");
            String protectedToken=LanCredentials.seal("v3/"+id+"/"+dev,login.getString("token"),true);
            if(!session.edit().putString("uid",id).putString("device",dev).putString("name",login.getString("name")).putString("credential",protectedToken).commit())throw new IOException();
            return new JSONObject().put("uid",id);
        }
        if("load".equals(op)){
            plugin.selectWorkspace(uid);
            return new JSONObject().put("uid",uid).put("device",device).put("name",session.getString("name",""));
        }
        if(uid.isEmpty()||!uid.equals(data.optString("uid"))||!uid.equals(plugin.accountId))return error("auth");
        if("logout".equals(op)){
            try{rpc("/logout",body);}catch(Exception ignored){}
            if(!session.edit().clear().commit())throw new IOException();
            return new JSONObject();
        }
        if(op.equals("devices")||op.equals("revoke")||op.equals("conflicts"))return rpc("/"+op,body);
        SQLiteDatabase db=plugin.helper.getWritableDatabase();
        if(!db.getPath().endsWith("/profile-"+uid+".sqlite"))throw new SecurityException();
        if(op.equals("wait"))return rpc("/wait",positions(db));
        if(!op.equals("sync"))throw new IOException();
        synchronized(WorkspaceClient.class){
            transfer.set(this);
            try{return exchange(db);}finally{transfer.remove();}
        }
    }
    static JSONObject positions(SQLiteDatabase db)throws Exception{
        return new JSONObject().put("checkpoint",Long.parseLong(LanSync.get(db,"checkpoint","0")))
            .put("objects",Long.parseLong(LanSync.get(db,"objCheckpoint","0")));
    }
    private JSONObject exchange(SQLiteDatabase db)throws Exception{
        SharedPreferences pref=context.getSharedPreferences("transfer-"+uid,0);
        if(!pref.edit().putString("device",device).commit())throw new IOException();
        JSONObject before=positions(db);
        for(int page=0;page<200;page++){
            JSONObject req;
            db.beginTransaction();
            try{req=LanSync.prepare(db);db.setTransactionSuccessful();}finally{db.endTransaction();}
            if(req.has("push"))LanSync.upload(context,db,pref,req.getJSONObject("push").getJSONObject("doc"));
            JSONObject reply=rpc("/exchange",req);
            JSONArray changes=reply.getJSONArray("changes");
            for(int i=0;i<changes.length();i++)LanSync.download(context,db,pref,changes.getJSONObject(i).getJSONObject("doc"));
            db.beginTransaction();
            try{LanSync.receive(db,req,reply);db.setTransactionSuccessful();}finally{db.endTransaction();}
            if(!req.has("push")&&!reply.getBoolean("more"))break;
        }
        LanObjects.sync(context,db,pref);
        JSONObject result=positions(db);
        long pending=android.database.DatabaseUtils.longForQuery(db,"SELECT (SELECT count(*) FROM lan_queue)+(SELECT count(*) FROM obj_queue)",null);
        boolean changed=before.getLong("checkpoint")!=result.getLong("checkpoint")||before.getLong("objects")!=result.getLong("objects");
        return result.put("pending",pending).put("applied",changed?1:0)
            .put("conflicts",rpc("/conflicts",new JSONObject()).getJSONArray("items"));
    }
}
