package com.zhiji.knowledgehub;

import android.database.sqlite.SQLiteDatabase;
import java.io.*;
import java.util.*;
import java.util.zip.*;
import org.json.*;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;
import org.robolectric.annotation.SQLiteMode;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk=28,manifest=Config.NONE)
@SQLiteMode(SQLiteMode.Mode.LEGACY)
public class VaultTest {
    static SQLiteDatabase library() {
        SQLiteDatabase db=SQLiteDatabase.create(null);
        db.execSQL("CREATE TABLE notes(id TEXT PRIMARY KEY NOT NULL,document TEXT NOT NULL)");
        Vault.upgrade(db);Desk.upgrade(db);
        return db;
    }
    @Test public void archiveRoundTripAndConflictRollback() throws Exception {
        try(SQLiteDatabase a=library();SQLiteDatabase b=library()){
            byte[] media=new byte[175001];new Random(821).nextBytes(media);
            String hash=Vault.ingest(a,new ByteArrayInputStream(media));
            assertEquals(hash,Vault.ingest(a,new ByteArrayInputStream(media)));
            String id=UUID.randomUUID().toString();
            JSONObject doc=new JSONObject().put("id",id).put("body","中文笔记").put("title","恢复演练")
                .put("created",1).put("updated",2).put("deleted",0).put("tags","测试").put("category","工作")
                .put("files",new JSONArray().put(new JSONObject().put("name","样本.bin").put("hash",hash)));
            a.execSQL("INSERT INTO notes VALUES(?,?)",new Object[]{id,doc.toString()});
            Vault.remember(a,id,doc.toString());
            ByteArrayOutputStream out=new ByteArrayOutputStream();
            Vault.exportAll(a,out,doc.toString());
            byte[] archived=out.toByteArray();
            for(int i=0;i<2;i++){
                b.beginTransaction();
                try{
                    assertEquals(doc.toString(),Vault.restore(b,new ByteArrayInputStream(archived)));
                    b.setTransactionSuccessful();
                }finally{b.endTransaction();}
            }
            assertEquals(doc.toString(),Vault.previous(b,id));
            assertEquals(1,Vault.revisions(b,id).length());
            out.reset();Vault.stream(b,hash,out);assertArrayEquals(media,out.toByteArray());
            JSONObject changed=new JSONObject(doc.toString()).put("body","本地新内容");
            b.execSQL("UPDATE notes SET document=? WHERE id=?",new Object[]{changed.toString(),id});
            b.beginTransaction();
            try{
                try{Vault.restore(b,new ByteArrayInputStream(archived));fail("expected conflict");}
                catch(IOException expected){assertTrue(expected.getMessage().contains("不同版本"));}
            }finally{b.endTransaction();}
            assertEquals(changed.toString(),Vault.previous(b,id));
        }
    }
}
