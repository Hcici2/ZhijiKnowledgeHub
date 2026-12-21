package com.zhiji.knowledgehub;

import android.database.Cursor;
import android.util.JsonWriter;
import android.database.sqlite.SQLiteDatabase;
import org.json.*;
import java.io.*;
import java.security.MessageDigest;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.zip.*;

final class Vault {
    static final long MANIFEST_LIMIT=64L*1024*1024;
    static final long ARCHIVE_LIMIT=4L*1024*1024*1024, STAGE_LIMIT=ARCHIVE_LIMIT+128L*1024*1024;
    static void upgrade(SQLiteDatabase db) {
        db.execSQL("CREATE TABLE history(id TEXT PRIMARY KEY NOT NULL,note TEXT NOT NULL,at INTEGER NOT NULL,document TEXT NOT NULL)");
        db.execSQL("CREATE INDEX note_history ON history(note,at)");
        db.execSQL("CREATE TABLE media(hash TEXT NOT NULL,part INTEGER NOT NULL,body BLOB NOT NULL,PRIMARY KEY(hash,part))");
    }
    static void remember(SQLiteDatabase db,String id,String doc) {
        db.execSQL("INSERT INTO history VALUES(?,?,?,?)",new Object[]{UUID.randomUUID().toString(),id,System.currentTimeMillis(),doc});
    }
    static String previous(SQLiteDatabase db,String id) {
        try(Cursor c=db.rawQuery("SELECT document FROM notes WHERE id=?",new String[]{id})){return c.moveToFirst()?c.getString(0):null;}
    }
    static String hex(byte[] hash) {
        StringBuilder s=new StringBuilder();
        for(byte b:hash)s.append(String.format(Locale.ROOT,"%02x",b&255));
        return s.toString();
    }
    // Caller owns the transaction. Chunks stay well below Android CursorWindow limits.
    static String ingest(SQLiteDatabase db,InputStream in) throws Exception {
        return ingest(db,in,new long[]{0});
    }
    static String ingest(SQLiteDatabase db,InputStream in,long[] budget) throws Exception {
        long used=0;String temp=UUID.randomUUID().toString();
        MessageDigest digest=MessageDigest.getInstance("SHA-256");
        byte[] buf=new byte[65536];int part=0,len;
        while((len=in.read(buf))!=-1){
            if(len==0)continue;
            used+=len;budget[0]+=len;
            if(used>256L*1024*1024||budget[0]>ARCHIVE_LIMIT)throw new IOException("附件超过单件 256 MiB 或合计 4 GiB 限制");
            if(part%16==0 && !(db.getPath()==null||db.getPath().equals(":memory:")) && new File(db.getPath()).getUsableSpace()<8L*1024*1024)throw new IOException("存储空间不足，操作已取消");
            digest.update(buf,0,len);
            db.execSQL("INSERT INTO media VALUES(?,?,?)",new Object[]{temp,part++,Arrays.copyOf(buf,len)});
        }
        if(part==0)db.execSQL("INSERT INTO media VALUES(?,0,?)",new Object[]{temp,new byte[0]});
        String hash=hex(digest.digest());
        db.delete("media","hash=?",new String[]{hash});
        // Keep chunk rows in place. Copying their blobs a second time doubles peak database allocation.
        db.execSQL("UPDATE media SET hash=? WHERE hash=?",new Object[]{hash,temp});
        return hash;
    }
    static long stream(SQLiteDatabase db,String hash,OutputStream out) throws Exception {
        MessageDigest digest=MessageDigest.getInstance("SHA-256");long count=0;
        try(Cursor c=db.rawQuery("SELECT body FROM media WHERE hash=? ORDER BY part",new String[]{hash})){
            if(!c.moveToFirst())throw new IOException("缺少附件原件");
            do{byte[] b=c.getBlob(0);out.write(b);digest.update(b);count+=b.length;}while(c.moveToNext());
        }
        if(!hash.equals(hex(digest.digest())))throw new IOException("附件校验失败");
        return count;
    }
    static JSONArray revisions(SQLiteDatabase db,String note) throws Exception {
        JSONArray result=new JSONArray();
        try(Cursor c=db.rawQuery("SELECT id,note,at,document FROM history "+(note==null?"":"WHERE note=?")+" ORDER BY at DESC,id",note==null?null:new String[]{note})){
            while(c.moveToNext())result.put(new JSONObject().put("id",c.getString(0)).put("note",c.getString(1)).put("at",c.getLong(2)).put("document",new JSONObject(c.getString(3))));
        }
        return result;
    }
    static void checkDocument(JSONObject n) throws Exception {
        String id=n.getString("id");
        if(!UUID.fromString(id).toString().equalsIgnoreCase(id))throw new IOException("笔记 ID 无效");
        for(String k:new String[]{"title","body","category","tags"})if(!(n.get(k) instanceof String))throw new IOException("笔记字段无效");
        for(String k:new String[]{"updated","created","deleted"})if(!(n.get(k) instanceof Number)||n.getLong(k)<0)throw new IOException("笔记日期无效");
        if(n.has("files")){
            JSONArray files=n.getJSONArray("files");
            for(int j=0;j<files.length();j++){JSONObject f=files.getJSONObject(j);
                if(!f.getString("hash").matches("[0-9a-f]{64}")||f.getString("name").isEmpty())throw new IOException("附件属性无效");}
        }
    }
    static void checkFiles(SQLiteDatabase db,JSONObject n) throws Exception {
        JSONArray files=n.optJSONArray("files");
        if(files==null)return;
        for(int j=0;j<files.length();j++)try(Cursor c=db.rawQuery("SELECT 1 FROM media WHERE hash=? LIMIT 1",new String[]{files.getJSONObject(j).getString("hash")})){
            if(!c.moveToFirst())throw new IOException("备份缺少关联附件");
        }
    }
    static int collectUnused(SQLiteDatabase db)throws Exception{
        Set<String> refs=new HashSet<>();List<String> unused=new ArrayList<>();
        try(Cursor c=db.rawQuery("SELECT document FROM notes UNION ALL SELECT document FROM history",null)){
            while(c.moveToNext()){
                JSONObject n=new JSONObject(c.getString(0));checkDocument(n);
                JSONArray files=n.optJSONArray("files");
                if(files!=null)for(int i=0;i<files.length();i++)refs.add(files.getJSONObject(i).getString("hash"));
            }
        }
        JSONArray standalone=LanObjects.shared(db);
        for(int i=0;i<standalone.length();i++){
            JSONObject d=standalone.getJSONObject(i);
            if("file".equals(d.optString("kind")))refs.add(d.getJSONObject("document").getJSONArray("files").getJSONObject(0).getString("hash"));
        }
        try(Cursor c=db.rawQuery("SELECT DISTINCT hash FROM media",null)){while(c.moveToNext())if(!refs.contains(c.getString(0)))unused.add(c.getString(0));}
        for(String hash:unused)db.delete("media","hash=?",new String[]{hash});
        return unused.size();
    }
    // Enforce the limits on actual uncompressed UTF-8 bytes before passing
    // them to ZIP. Closing this one entry must leave the rest of the ZIP open.
    static final class ManifestOutput extends OutputStream {
        private final OutputStream zip;
        private final MessageDigest digest;
        private final long available;
        private long bytes;
        ManifestOutput(OutputStream zip,MessageDigest digest,long mediaBytes){
            this.zip=zip;
            this.digest=digest;
            this.available=ARCHIVE_LIMIT-mediaBytes;
        }
        @Override public void write(int b)throws IOException{
            write(new byte[]{(byte)b},0,1);
        }
        @Override public void write(byte[] b,int offset,int length)throws IOException{
            if(bytes+length>MANIFEST_LIMIT)throw new IOException("笔记清单超过 64 MiB，本次未完成备份");
            if(bytes+length>available)throw new IOException("资料超过当前完整备份限制");
            zip.write(b,offset,length);
            digest.update(b,offset,length);
            bytes+=length;
        }
    }
    private static void jsonValue(JsonWriter out,Object value)throws Exception{
        if(value instanceof JSONObject){
            JSONObject obj=(JSONObject)value;
            out.beginObject();
            for(Iterator<String> it=obj.keys();it.hasNext();){
                String key=it.next();
                jsonValue(out.name(key),obj.get(key));
            }
            out.endObject();
        }else if(value instanceof JSONArray){
            JSONArray list=(JSONArray)value;
            out.beginArray();
            for(int i=0;i<list.length();i++)jsonValue(out,list.get(i));
            out.endArray();
        }else if(value instanceof String)out.value((String)value);
        else if(value instanceof Number)out.value((Number)value);
        else if(value instanceof Boolean)out.value((boolean)value);
        else if(value==JSONObject.NULL)out.nullValue();
        else throw new IOException("备份中包含不支持的字段");
    }
    private static void manifest(SQLiteDatabase db,OutputStream bytes,String draft)throws Exception{
        try(JsonWriter out=new JsonWriter(new BufferedWriter(new OutputStreamWriter(bytes,StandardCharsets.UTF_8)))){
            out.beginObject().name("format").value("zhiji-vault").name("schema").value(3);
            out.name("loose").beginArray();
            JSONArray standalone=LanObjects.shared(db);
            for(int i=0;i<standalone.length();i++){
                JSONObject d=standalone.getJSONObject(i);
                if("file".equals(d.optString("kind"))){checkFiles(db,d.getJSONObject("document"));jsonValue(out,d);}
            }
            out.endArray();
            out.name("desk").beginArray();
            try(Cursor c=db.rawQuery("SELECT doc FROM desk ORDER BY rowid",null)){
                while(c.moveToNext())jsonValue(out,new JSONObject(c.getString(0)));
            }
            out.endArray().name("notes").beginArray();
            try(Cursor c=db.rawQuery("SELECT document FROM notes ORDER BY id",null)){
                while(c.moveToNext()){
                    JSONObject note=new JSONObject(c.getString(0));
                    checkFiles(db,note);
                    jsonValue(out,note);
                }
            }
            out.endArray().name("history").beginArray();
            try(Cursor c=db.rawQuery("SELECT id,note,at,document FROM history ORDER BY at DESC,id",null)){
                while(c.moveToNext()){
                    JSONObject note=new JSONObject(c.getString(3));
                    checkFiles(db,note);
                    out.beginObject().name("id").value(c.getString(0)).name("note").value(c.getString(1))
                            .name("at").value(c.getLong(2)).name("document");
                    jsonValue(out,note);
                    out.endObject();
                }
            }
            out.endArray().name("draft").value(draft).endObject();
        }
    }
    static void exportAll(SQLiteDatabase db,OutputStream output,String draft) throws Exception {
        long mediaBytes=0;
        try(Cursor c=db.rawQuery("SELECT SUM(total),MAX(total),COUNT(*) FROM (SELECT SUM(length(body)) total FROM media GROUP BY hash)",null)){
            if(c.moveToFirst()){
                mediaBytes=c.getLong(0);
                if(mediaBytes>ARCHIVE_LIMIT||c.getLong(1)>268435456L||c.getLong(2)>16382)
                    throw new IOException("资料超过当前完整备份限制");
            }
        }
        MessageDigest sha=MessageDigest.getInstance("SHA-256");
        int originals=0;
        try(ZipOutputStream zip=new ZipOutputStream(output)){
            zip.putNextEntry(new ZipEntry("library.json"));
            manifest(db,new ManifestOutput(zip,sha,mediaBytes),draft);
            zip.closeEntry();
            String digest=hex(sha.digest());
            try(Cursor c=db.rawQuery("SELECT DISTINCT hash FROM media",null)){
                while(c.moveToNext()){originals++;String h=c.getString(0);zip.putNextEntry(new ZipEntry("media/"+h));stream(db,h,zip);zip.closeEntry();}
            }
            zip.putNextEntry(new ZipEntry("complete.txt"));
            zip.write((digest+" "+originals).getBytes(StandardCharsets.US_ASCII));zip.closeEntry();
        }
    }
    static void stage(InputStream in,File file)throws Exception{
        try(OutputStream out=new FileOutputStream(file)){
            byte[] buf=new byte[65536];long count=0;int len;
            while((len=in.read(buf))!=-1){
                count+=len;if(count>STAGE_LIMIT||file.getUsableSpace()<8L*1024*1024)throw new IOException("备份文件过大或暂存空间不足");
                out.write(buf,0,len);
            }
        }
    }
    static void preflight(SQLiteDatabase db,File file)throws Exception{
        long total=0;Set<String> paths=new HashSet<>();
        try(ZipFile zip=new ZipFile(file)){
            Enumeration<? extends ZipEntry> e=zip.entries();
            while(e.hasMoreElements()){
                ZipEntry z=e.nextElement();String name=z.getName();long size=z.getSize();
                long limit=name.equals("library.json")?MANIFEST_LIMIT:name.equals("complete.txt")?96:name.matches("media/[0-9a-f]{64}")?256L*1024*1024:-1;
                if(!paths.add(name)||paths.size()>16384||size<0||size>limit)throw new IOException("备份目录、条目或大小无效");
                total+=size;if(total>ARCHIVE_LIMIT)throw new IOException("备份展开后超过 4 GiB");
            }
            if(!paths.contains("library.json")||!paths.contains("complete.txt"))throw new IOException("备份不完整");
            if(!db.getPath().equals(":memory:") && new File(db.getPath()).getUsableSpace()<2*total+8L*1024*1024)throw new IOException("缺少用于事务恢复的临时空间");
        }
    }
    // Must run inside a single transaction. Any conflicting identity aborts the entire import.
    static String restore(SQLiteDatabase db,InputStream input) throws Exception {
        JSONObject manifest=null;String digest=null;boolean complete=false;int originals=0;
        long[] budget={0};Set<String> entries=new HashSet<>();
        try(ZipInputStream zip=new ZipInputStream(input)){
            ZipEntry entry;
            while((entry=zip.getNextEntry())!=null){
                if(entries.size()>16384 || entry.getSize()>256L*1024*1024)throw new IOException("备份条目超限");
                String path=entry.getName();if(complete||!entries.add(path))throw new IOException("重复的备份项目");
                if(path.equals("library.json")){
                    ByteArrayOutputStream text=new ByteArrayOutputStream();byte[] buf=new byte[8192];int n;
                    while((n=zip.read(buf))!=-1){if(text.size()+n>MANIFEST_LIMIT)throw new IOException("笔记清单超过可导入大小");text.write(buf,0,n);}
                    budget[0]+=text.size();
                    digest=hex(MessageDigest.getInstance("SHA-256").digest(text.toByteArray()));
                    manifest=new JSONObject(text.toString("UTF-8"));
                }else if(path.equals("complete.txt")){
                    String expected=digest+" "+originals;
                    for(byte b:expected.getBytes(StandardCharsets.US_ASCII))if(zip.read()!=(b&255))throw new IOException("备份完整标记校验失败");
                    if(zip.read()!=-1)throw new IOException("备份标记异常");
                    complete=true;
                }else{
                    if(!path.matches("media/[0-9a-f]{64}")||!path.substring(6).equals(ingest(db,zip,budget)))throw new IOException("附件哈希或路径无效");
                    originals++;
                }
                zip.closeEntry();
            }
        }
        if(budget[0]>ARCHIVE_LIMIT)throw new IOException("备份累计大小超限");
        if(!complete||manifest==null||!"zhiji-vault".equals(manifest.getString("format"))||(manifest.getInt("schema")<2||manifest.getInt("schema")>3))throw new IOException("不支持的备份");
        JSONArray standalone=manifest.optJSONArray("loose");
        if(standalone!=null&&standalone.length()>0){
            if(!db.getPath().contains("/profile-"))throw new IOException("独立附件请在原账号恢复");
            for(int i=0;i<standalone.length();i++)LanObjects.saveLoose(db,standalone.getJSONObject(i));
        }
        JSONArray notes=manifest.getJSONArray("notes");
        Set<String> ids=new HashSet<>();
        for(int i=0;i<notes.length();i++){
            JSONObject n=notes.getJSONObject(i);checkDocument(n);checkFiles(db,n);
            String id=n.getString("id"), old=previous(db,id);
            if(!ids.add(id))throw new IOException("笔记 ID 重复");
            if(old==null)db.execSQL("INSERT INTO notes VALUES(?,?)",new Object[]{id,n.toString()});
            else if(!old.equals(n.toString()))throw new IOException("同一笔记存在不同版本，已取消恢复");
        }
        JSONArray records=manifest.getJSONArray("history");
        for(int i=0;i<records.length();i++){
            JSONObject r=records.getJSONObject(i), n=r.getJSONObject("document");checkDocument(n);checkFiles(db,n);
            String note=r.getString("note"),id=r.getString("id");long at=r.getLong("at");
            UUID.fromString(id);
            if(!ids.contains(note)||!note.equals(n.getString("id")))throw new IOException("历史版本关联无效");
            try(Cursor c=db.rawQuery("SELECT note,at,document FROM history WHERE id=?",new String[]{id})){
                if(c.moveToFirst()){
                    if(!note.equals(c.getString(0))||at!=c.getLong(1)||!n.toString().equals(c.getString(2)))throw new IOException("历史版本冲突");
                }else db.execSQL("INSERT INTO history VALUES(?,?,?,?)",new Object[]{id,note,at,n.toString()});
            }
        }
        if(manifest.getInt("schema")==3)Desk.importRows(db,manifest.getJSONArray("desk"));
        return manifest.optString("draft","");
    }
}
