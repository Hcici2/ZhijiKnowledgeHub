package com.zhiji.knowledgehub;

import java.io.*;
import java.security.*;
import java.util.*;
import javax.crypto.*;
import javax.crypto.spec.*;

// Small portable encrypted archives use one authenticated message. Cap memory before allocation.
final class SealedBackup {
    static final int LIMIT=24*1024*1024;
    static final byte[] MAGIC={90,72,66,75,1};
    static Cipher cipher(int mode,char[] password,byte[] salt,byte[] iv)throws Exception{
        PBEKeySpec spec=new PBEKeySpec(password,salt,600000,256);
        byte[] key=null;
        try{
            key=SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).getEncoded();
            Cipher c=Cipher.getInstance("AES/GCM/NoPadding");
            c.init(mode,new SecretKeySpec(key,"AES"),new GCMParameterSpec(128,iv));c.updateAAD(MAGIC);return c;
        }finally{spec.clearPassword();Arrays.fill(password,'\0');if(key!=null)Arrays.fill(key,(byte)0);}
    }
    static void encrypt(File src,OutputStream dst,String password)throws Exception{
        if(src.length()>LIMIT)throw new IOException("加密备份上限为 24 MiB，请使用 ZIP 备份");
        if(password.length()<10)throw new IOException("请设置至少 10 位备份口令");
        byte[] salt=new byte[16],iv=new byte[12];SecureRandom random=new SecureRandom();random.nextBytes(salt);random.nextBytes(iv);
        Cipher c=cipher(Cipher.ENCRYPT_MODE,password.toCharArray(),salt,iv);
        dst.write(MAGIC);dst.write(salt);dst.write(iv);
        try(InputStream in=new FileInputStream(src)){copyCipher(in,dst,c,LIMIT);}
    }
    static void decrypt(InputStream src,File dst,String password)throws Exception{
        DataInputStream in=new DataInputStream(src);byte[] magic=new byte[MAGIC.length],salt=new byte[16],iv=new byte[12];
        in.readFully(magic);if(!Arrays.equals(MAGIC,magic))throw new IOException("请选择加密备份文件");
        in.readFully(salt);in.readFully(iv);
        Cipher c=cipher(Cipher.DECRYPT_MODE,password.toCharArray(),salt,iv);
        try(OutputStream out=new FileOutputStream(dst)){copyCipher(in,out,c,LIMIT+16);}
    }
    static void copyCipher(InputStream in,OutputStream out,Cipher c,int limit)throws Exception{
        int total=0,n;byte[] buf=new byte[32768];
        while((n=in.read(buf))!=-1){total+=n;if(total>limit)throw new IOException("加密备份过大");byte[] part=c.update(buf,0,n);if(part!=null)out.write(part);}
        out.write(c.doFinal());
    }
}
