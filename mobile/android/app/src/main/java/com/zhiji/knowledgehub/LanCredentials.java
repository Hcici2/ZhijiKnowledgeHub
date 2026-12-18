package com.zhiji.knowledgehub;

import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.util.Arrays;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** Protects two device-local credentials only. They never enter a data backup. */
final class LanCredentials {
    private static final String ALIAS="zhiji.lan.credentials.v1";
    private static final String STORE="AndroidKeyStore";
    private static final String FORMAT="lan-sealed-version";
    private static final int IV_BYTES=12;
    private static final int TAG_BITS=128;

    static final class Locked extends IOException {
        Locked(){super("本机同步凭据不可用。请解锁设备后重试，仍失败请保留应用和资料，核对设备身份及计时归属。");}
    }

    // Key creation is permitted only for an initial identity / legacy migration.
    // An unreadable ciphertext must never cause a replacement key to be generated.
    static SecretKey loadKey(boolean create) throws Exception {
        KeyStore store=KeyStore.getInstance(STORE);
        store.load(null);
        Key found=store.getKey(ALIAS,null);
        if(found instanceof SecretKey)return (SecretKey)found;
        if(!create||store.containsAlias(ALIAS))throw new Locked();
        KeyGenerator generator=KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES,STORE);
        generator.init(new KeyGenParameterSpec.Builder(ALIAS,KeyProperties.PURPOSE_ENCRYPT|KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256).setRandomizedEncryptionRequired(true).build());
        return generator.generateKey();
    }

    private static String open(String binding,String sealed)throws Locked {
        try {
            byte[] bytes=Base64.decode(sealed,Base64.NO_WRAP);
            if(bytes.length<=IV_BYTES+TAG_BITS/8)throw new Locked();
            Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.DECRYPT_MODE,loadKey(false),new GCMParameterSpec(TAG_BITS,bytes,0,IV_BYTES));
            cipher.updateAAD(binding.getBytes(StandardCharsets.UTF_8));
            return new String(cipher.doFinal(bytes,IV_BYTES,bytes.length-IV_BYTES),StandardCharsets.UTF_8);
        } catch(Exception unavailable){throw new Locked();}
    }

    private static String seal(String binding,String clear,boolean create)throws Locked {
        try {
            if(clear.isEmpty())throw new Locked();
            Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.ENCRYPT_MODE,loadKey(create));
            cipher.updateAAD(binding.getBytes(StandardCharsets.UTF_8));
            byte[] iv=cipher.getIV(),data=cipher.doFinal(clear.getBytes(StandardCharsets.UTF_8));
            if(iv.length!=IV_BYTES)throw new Locked();
            byte[] bytes=Arrays.copyOf(iv,IV_BYTES+data.length);
            System.arraycopy(data,0,bytes,IV_BYTES,data.length);
            String sealed=Base64.encodeToString(bytes,Base64.NO_WRAP);
            if(!clear.equals(open(binding,sealed)))throw new Locked();
            return sealed;
        } catch(Exception unavailable){throw new Locked();}
    }

    private static final String IDENTITY="zhiji/lan/v1/identity";
    private static String peerBinding(String pin,String device)throws Locked {
        // The host/port may legitimately change after Wi-Fi reconnection.
        if(!pin.matches("[0-9a-f]{64}")||device.isEmpty())throw new Locked();
        return "zhiji/lan/v1/peer/"+pin+"/"+device;
    }
    private static String peerBinding(SharedPreferences pref)throws Locked {
        return peerBinding(pref.getString("pin",""),pref.getString("device",""));
    }
    private static String read(SharedPreferences pref,String field,String binding)throws Locked {
        if(pref.getInt(FORMAT,0)!=1)throw new Locked();
        return open(binding,pref.getString(field+".sealed",""));
    }
    private static SharedPreferences.Editor put(SharedPreferences.Editor ed,String field,String sealed){
        return ed.putString(field+".sealed",sealed).putInt(FORMAT,1);
    }

    // Stage and authenticate before retiring the existing field. Crashes between
    // the two commits resume by checking both copies. Never prefer stale plaintext.
    private static void migrate(SharedPreferences pref,String field,String binding,boolean create)throws Locked {
        if(!pref.contains(field))return;
        String clear=pref.getString(field,"");
        if(!pref.contains(FORMAT)&&!pref.contains(field+".sealed")){
            String sealed=seal(binding,clear,create);
            if(!put(pref.edit(),field,sealed).commit())throw new Locked();
        }
        if(!read(pref,field,binding).equals(clear)||!pref.edit().remove(field).commit())throw new Locked();
    }
    static void migrate(SharedPreferences peer,SharedPreferences identity)throws Locked {
        boolean first=!identity.contains(FORMAT)&&!identity.contains("key.sealed")&&!peer.contains(FORMAT)&&!peer.contains("token.sealed");
        migrate(identity,"key",IDENTITY,first);
        if(peer.contains("token"))migrate(peer,"token",peerBinding(peer),first&&!identity.contains(FORMAT));
    }
    static String identity(SharedPreferences pref,boolean firstPair)throws Locked {
        if(!pref.contains(FORMAT)&&!pref.contains("key.sealed")&&!pref.contains("key")&&firstPair){
            byte[] bytes=new byte[32];
            new SecureRandom().nextBytes(bytes);
            if(!put(pref.edit(),"key",seal(IDENTITY,Vault.hex(bytes),true)).commit())throw new Locked();
        }
        String proof=read(pref,"key",IDENTITY);
        if(!proof.matches("[a-f0-9]{64}"))throw new Locked();
        return proof;
    }
    static boolean paired(SharedPreferences peer){return peer.contains("token.sealed");}
    static String token(SharedPreferences peer)throws Locked {return read(peer,"token",peerBinding(peer));}
    static SharedPreferences.Editor bind(SharedPreferences.Editor ed,String pin,String device,String token)throws Locked {
        return put(ed.remove("token"),"token",seal(peerBinding(pin,device),token,false));
    }
}
