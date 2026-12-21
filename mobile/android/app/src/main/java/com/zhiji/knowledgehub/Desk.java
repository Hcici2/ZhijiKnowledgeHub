package com.zhiji.knowledgehub;

import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;
import android.os.SystemClock;
import android.provider.Settings;
import org.json.*;
import java.util.*;
import java.io.IOException;

final class Desk {
    static SQLiteOpenHelper database(Context ctx) {
        return new SQLiteOpenHelper(ctx,WorkspaceClient.database(ctx),null,3) {
            public void onCreate(SQLiteDatabase db) {
                db.execSQL("CREATE TABLE notes(id TEXT PRIMARY KEY NOT NULL, document TEXT NOT NULL)");
                Vault.upgrade(db);
                db.execSQL("CREATE TABLE meta(name TEXT PRIMARY KEY NOT NULL,value TEXT NOT NULL)");
                upgrade(db);
            }
            public void onUpgrade(SQLiteDatabase db,int from,int to) {
                if(from<1 || to!=3)throw new IllegalStateException("不支持的资料库版本");
                if(from==1)Vault.upgrade(db);
                upgrade(db);
            }
        };
    }
    static void upgrade(SQLiteDatabase db){
        db.execSQL("CREATE TABLE desk(id TEXT PRIMARY KEY,kind TEXT NOT NULL,doc TEXT NOT NULL)");
        db.execSQL("CREATE INDEX desk_kind ON desk(kind)");
        db.execSQL("CREATE UNIQUE INDEX one_timer ON desk(kind) WHERE kind='active'");
    }
    static class Clock {
        long wall,elapsed; int boot; String device="";
        Clock(long w,long e,int b){wall=w;elapsed=e;boot=b;}
        Clock(Context ctx){this(System.currentTimeMillis(),SystemClock.elapsedRealtime(),Settings.Global.getInt(ctx.getContentResolver(),"boot_count",-1));
            android.content.SharedPreferences prefs=ctx.getSharedPreferences("clock",Context.MODE_PRIVATE);
            device=prefs.getString("identity","");
            if(device.isEmpty()){device=UUID.randomUUID().toString();if(!prefs.edit().putString("identity",device).commit())device="";}
        }
    }
    static JSONArray all(SQLiteDatabase db)throws Exception{
        JSONArray a=new JSONArray();
        try(Cursor c=db.rawQuery("SELECT doc FROM desk ORDER BY rowid",null)){while(c.moveToNext())a.put(new JSONObject(c.getString(0)));}
        return a;
    }
    static JSONObject find(SQLiteDatabase db,String id)throws Exception{
        try(Cursor c=db.rawQuery("SELECT doc FROM desk WHERE id=?",new String[]{id})){if(c.moveToFirst())return new JSONObject(c.getString(0));}
        throw new IOException("项目已不存在");
    }
    static JSONObject active(SQLiteDatabase db)throws Exception{
        try(Cursor c=db.rawQuery("SELECT doc FROM desk WHERE kind='active'",null)){return c.moveToFirst()?new JSONObject(c.getString(0)):null;}
    }
    static JSONObject fresh(String kind,Clock t)throws Exception{return new JSONObject().put("id",UUID.randomUUID().toString()).put("kind",kind).put("created",t.wall).put("deleted",0);}
    static void put(SQLiteDatabase db,JSONObject d)throws Exception {
        db.execSQL("INSERT OR REPLACE INTO desk VALUES(?,?,?)",new Object[]{d.getString("id"),d.getString("kind"),d.toString()});
    }
    static void save(SQLiteDatabase db,JSONObject d,Clock t)throws Exception{d.put("revision",d.optLong("revision")+1).put("updated",t.wall);put(db,d);}
    static JSONObject segment(JSONObject run)throws Exception{
        JSONArray a=run.getJSONArray("intervals");return a.getJSONObject(a.length()-1);
    }
    static long length(JSONObject s,Clock t)throws Exception{
        if(s.has("duration"))return s.getLong("duration");
        return Math.max(0,t.boot>=0 && s.getInt("boot")==t.boot && t.device.equals(s.optString("device"))?t.elapsed-s.getLong("elapsed"):t.wall-s.getLong("start"));
    }
    static long worked(JSONObject r,Clock t)throws Exception{
        long sum=0;JSONArray a=r.getJSONArray("intervals");
        for(int i=0;i<a.length();i++){JSONObject s=a.getJSONObject(i);if(s.getBoolean("work"))sum+=length(s,t);}return sum;
    }
    static void open(JSONObject r,boolean work,Clock t)throws Exception{
        r.getJSONArray("intervals").put(new JSONObject().put("id",UUID.randomUUID().toString()).put("work",work).put("start",t.wall).put("elapsed",t.elapsed).put("boot",t.boot).put("device",t.device));
    }
    static void close(JSONObject s,long duration)throws Exception{s.put("duration",duration).put("end",s.getLong("start")+duration);}
    static void finish(SQLiteDatabase db,JSONObject r,boolean done,Clock t,long cut)throws Exception{
        JSONObject s=segment(r); long duration=Math.max(0,length(s,t)-cut);close(s,duration);
        long end=cut==0?t.wall:s.getLong("end");
        r.put("kind","run").put("ended",end).put("recorded",t.wall).put("worked",worked(r,t));save(db,r,t);
        if(done){JSONObject task=find(db,r.getString("task"));task.put("completed",end);save(db,task,t);}
    }
    static boolean reconcile(SQLiteDatabase db,Clock t)throws Exception{
        JSONObject r=active(db);
        if(r!=null && !t.device.isEmpty() && !t.device.equals(segment(r).optString("device"))){
            r.put("kind","held").put("clockWarning","备份来自其他设备，执行归属待确认");save(db,r,t);return false;
        }
        if(r!=null && (!segment(r).optString("device").isEmpty()) && !r.has("clockWarning")){
            JSONObject s=segment(r);long discrepancy=Math.abs((t.wall-s.getLong("start"))-(t.elapsed-s.getLong("elapsed")));
            if(s.getInt("boot")!=t.boot||discrepancy>120000){
                r.put("clockWarning",s.getInt("boot")!=t.boot?"系统已重启，当前区间按墙钟估算":"系统时间已调整，本次用时按单调时钟计算");save(db,r,t);
            }
        }
        if(r==null||!segment(r).getBoolean("work")||r.optLong("target")==0||r.optBoolean("expired"))return false;
        long excess=worked(r,t)-r.getLong("target");if(excess<0)return false;
        r.put("expired",true);
        if("continue".equals(r.getString("policy")))save(db,r,t);
        else finish(db,r,"complete".equals(r.getString("policy")),t,excess);
        return true;
    }
    static void command(SQLiteDatabase db,String op,JSONObject in,Clock t)throws Exception{
        if(op.equals("read"))return;
        if(op.equals("review")){
            String day=in.getString("day");
            java.text.SimpleDateFormat f=new java.text.SimpleDateFormat("yyyy-MM-dd",Locale.ROOT);f.setLenient(false);
            if(!day.equals(f.format(f.parse(day))))throw new IOException("日期无效");
            String id=UUID.nameUUIDFromBytes(("review:"+day).getBytes("UTF-8")).toString();
            JSONObject d;
            try(Cursor c=db.rawQuery("SELECT doc FROM desk WHERE id=?",new String[]{id})){d=c.moveToFirst()?new JSONObject(c.getString(0)):fresh("review",t).put("id",id);}
            // DeskAlarm.process calls us inside the same write transaction as save().
            if(in.has("expectedBody") && !d.optString("body","").equals(in.getString("expectedBody")))
                throw new IOException("回顾已更新，请先比较再保存");
            save(db,d.put("day",day).put("body",in.getString("body")),t);return;
        }
        String id=in.optString("id");JSONObject d=id.isEmpty()?fresh("task",t):find(db,id);
        if(!"task".equals(d.getString("kind")))throw new IOException("任务无效");
        JSONObject r=active(db);boolean mine=r!=null && d.getString("id").equals(r.getString("task"));
        if(op.equals("take")){
            JSONObject h=find(db,in.getString("offer"));
            if(!"handoff".equals(h.getString("kind")) || !"offered".equals(h.getString("state"))||
                !id.equals(h.getString("task"))||!h.getString("targetDevice").equals(LanSync.get(db,"device","")))throw new IOException("此交接未授权本机");
            command(db,"start",new JSONObject().put("id",id).put("target",h.getLong("remaining")).put("policy",h.getString("policy")),t);
            JSONObject started=active(db);save(db,started.put("predecessor",h.getString("predecessor")),t);
            save(db,h.put("state","accepted"),t);return;
        }
        if(op.equals("task")){
            String title=in.getString("title").trim();if(title.isEmpty())throw new IOException("请填写任务名称");
            String note=in.optString("note");if(!note.isEmpty()&&Vault.previous(db,note)==null)throw new IOException("关联笔记不存在");
            for(String key:new String[]{"plan","due","reminder","budget"})d.put(key,Math.max(0,in.optLong(key)));
            if(d.optLong("notifiedFor")!=d.optLong("reminder"))d.remove("notifiedFor");
            save(db,d.put("title",title).put("note",note),t);return;
        }
        if(id.isEmpty())throw new IOException("缺少任务");
        if(op.equals("restore")){save(db,d.put("deleted",0),t);return;}
        if(d.optLong("deleted")!=0)throw new IOException("请先恢复任务");
        if(op.equals("delete")||op.equals("complete")||op.equals("undo")){
            if(mine&&!op.equals("undo"))finish(db,r,false,t,0);
            if(op.equals("delete"))d.put("deleted",t.wall);
            else if(op.equals("undo")||d.optLong("completed")==0)d.put("completed",op.equals("undo")?0:t.wall);
            save(db,d,t);return;
        }
        if(op.equals("start")){
            try(Cursor c=db.rawQuery("SELECT 1 FROM desk WHERE kind='remote' LIMIT 1",null)){if(c.moveToFirst())throw new IOException("另一台设备正在执行，请先在执行设备结束并同步");}
            if(r!=null||d.optLong("completed")!=0)throw new IOException("请先结束活动计时或取消完成");
            long target=in.optLong("target");String policy=in.optString("policy","stop");
            if(target<0||target>31536000000L||!Arrays.asList("stop","complete","continue").contains(policy))throw new IOException("计时参数无效");
            r=fresh("active",t).put("task",id).put("target",target).put("policy",policy).put("intervals",new JSONArray());
            open(r,true,t);save(db,r,t);return;
        }
        if(!mine||!r.getString("id").equals(in.optString("run")))throw new IOException("计时状态已变化，请刷新");
        if(op.equals("offer")){
            if(!"windows".equals(in.optString("targetDevice")))throw new IOException("交接设备无效");
            long remaining=Math.max(0,r.optLong("target")-worked(r,t));
            finish(db,r,false,t,0);
            save(db,fresh("handoff",t).put("task",id).put("predecessor",r.getString("id")).put("remaining",remaining)
                .put("policy",r.getString("policy")).put("targetDevice","windows").put("state","offered"),t);return;
        }
        if(op.equals("end")){finish(db,r,false,t,0);return;}
        boolean pause=op.equals("pause");if(!pause&&!op.equals("resume"))throw new IOException("未知操作");
        JSONObject s=segment(r);
        if(s.getBoolean("work")==pause){close(s,length(s,t));open(r,!pause,t);save(db,r,t);}
    }
    static void importRows(SQLiteDatabase db,JSONArray a)throws Exception{
        for(int i=0;i<a.length();i++){
            JSONObject d=a.getJSONObject(i);String id=d.getString("id"),kind=d.getString("kind");UUID.fromString(id);
            if(!Arrays.asList("task","review","run","active","remote","held","handoff").contains(kind)||d.getLong("revision")<1)throw new IOException("备份实体无效");
            if(kind.equals("task") && d.getString("title").trim().isEmpty())throw new IOException("备份任务名称无效");
            if(kind.equals("review")){
                String day=d.getString("day");d.getString("body");
                if(!id.equals(UUID.nameUUIDFromBytes(("review:"+day).getBytes("UTF-8")).toString()))throw new IOException("回顾日期不匹配");
            }
            if(kind.equals("active")||kind.equals("run")){
                segment(d);UUID.fromString(d.getString("task"));
                if(d.getLong("target")<0||!Arrays.asList("continue","stop","complete").contains(d.getString("policy")))throw new IOException("计时参数无效");
                JSONArray spans=d.getJSONArray("intervals");
                for(int j=0;j<spans.length();j++){
                    JSONObject span=spans.getJSONObject(j);
                    if(span.getLong("start")<0||span.getLong("elapsed")<0||span.getBoolean("work")!=(j%2==0)||
                        span.has("duration")!=(kind.equals("run")||j+1<spans.length())||span.optLong("duration")<0)throw new IOException("计时区间无效");
                    span.getInt("boot");
                }
            }
            try(Cursor c=db.rawQuery("SELECT doc FROM desk WHERE id=?",new String[]{id})){
                if(c.moveToFirst()){if(!d.toString().equals(c.getString(0)))throw new IOException("任务或回顾版本冲突");}
                else db.execSQL("INSERT INTO desk VALUES(?,?,?)",new Object[]{id,kind,d.toString()});
            }
        }
        for(int i=0;i<a.length();i++){JSONObject d=a.getJSONObject(i);if(d.has("task")&&!"task".equals(find(db,d.getString("task")).getString("kind")))throw new IOException("计时关联无效");}
    }
}
