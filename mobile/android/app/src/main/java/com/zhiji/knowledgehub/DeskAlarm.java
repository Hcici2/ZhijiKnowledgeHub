package com.zhiji.knowledgehub;

import android.app.*;
import android.content.*;
import android.database.sqlite.*;
import android.os.Build;
import org.json.*;

public class DeskAlarm extends BroadcastReceiver {
    static final String CHANNEL="local_tasks";
    static boolean allowed(Context c){
        if(Build.VERSION.SDK_INT>=33 && c.checkSelfPermission("android.permission.POST_NOTIFICATIONS")!=0)return false;
        NotificationManager m=c.getSystemService(NotificationManager.class);
        if(Build.VERSION.SDK_INT>=26 && m.getNotificationChannel(CHANNEL)!=null && m.getNotificationChannel(CHANNEL).getImportance()==0)return false;
        return m.areNotificationsEnabled();
    }
    static void notifyUser(Context c){
        if(!allowed(c))return;
        NotificationManager m=c.getSystemService(NotificationManager.class);
        Notification.Builder b;
        if(Build.VERSION.SDK_INT>=26){
            m.createNotificationChannel(new NotificationChannel(CHANNEL,"任务与计时",NotificationManager.IMPORTANCE_DEFAULT));
            b=new Notification.Builder(c,CHANNEL);
        }else b=new Notification.Builder(c);
        PendingIntent open=PendingIntent.getActivity(c,0,new Intent(c,MainActivity.class),PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
        m.notify(5,b.setSmallIcon(android.R.drawable.ic_lock_idle_alarm).setContentTitle("知己 · 时间提醒")
            .setContentText("有任务或计时已到提醒时间").setContentIntent(open).setAutoCancel(true).build());
    }
    static synchronized JSONObject process(Context ctx,SQLiteDatabase db,String op,JSONObject args)throws Exception{
        Desk.Clock t=new Desk.Clock(ctx);long delay=Long.MAX_VALUE;boolean due;
        JSONArray rows;
        // Commit expiry independently so an obsolete pause/end cannot roll it back.
        db.beginTransaction();
        try{due=Desk.reconcile(db,t);db.setTransactionSuccessful();}finally{db.endTransaction();}
        db.beginTransaction();
        try{
            boolean superseded=false;
            if(due && args.has("run") && java.util.Arrays.asList("pause","resume","end","offer").contains(op)){
                JSONObject current=Desk.active(db);
                superseded=current==null||!args.optString("run").equals(current.optString("id"));
            }
            if(!superseded)Desk.command(db,op,args,t);
            rows=Desk.all(db);
            for(int i=0;i<rows.length();i++){
                JSONObject d=rows.getJSONObject(i);
                if("active".equals(d.getString("kind")) && Desk.segment(d).getBoolean("work") && d.optLong("target")>0 && !d.optBoolean("expired"))
                    delay=Math.min(delay,Math.max(1,d.getLong("target")-Desk.worked(d,t)));
                long remind=d.optLong("reminder");
                if(remind>0 && remind!=d.optLong("notifiedFor") && d.optLong("completed")==0 && d.optLong("deleted")==0){
                    if(remind<=t.wall){Desk.save(db,d.put("notifiedFor",remind),t);due=true;}
                    else delay=Math.min(delay,remind-t.wall);
                }
            }
            db.setTransactionSuccessful();
        }finally{db.endTransaction();}
        PendingIntent p=PendingIntent.getBroadcast(ctx,5,new Intent(ctx,DeskAlarm.class),PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
        AlarmManager m=ctx.getSystemService(AlarmManager.class);
        boolean delivery=allowed(ctx);
        try{
            if(delay==Long.MAX_VALUE)m.cancel(p);else m.setAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP,t.elapsed+delay,p);
            if(due)notifyUser(ctx);
        }catch(SecurityException unavailable){delivery=false;}
        return new JSONObject().put("rows",rows).put("wall",t.wall).put("elapsed",t.elapsed).put("boot",t.boot).put("device",t.device).put("notifications",delivery).put("due",due);
    }
    public void onReceive(Context c,Intent i){
        PendingResult pending=goAsync();
        new Thread(()->{try(SQLiteOpenHelper h=Desk.database(c)){process(c,h.getWritableDatabase(),"read",new JSONObject());}
            catch(Exception e){android.util.Log.e("Zhiji","任务提醒未能处理",e);}finally{pending.finish();}}).start();
    }
}
