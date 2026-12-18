package com.zhiji.knowledgehub;

import android.content.Context;
import android.content.SharedPreferences;
import android.database.sqlite.SQLiteDatabase;
import org.json.JSONObject;
import org.junit.*;
import org.junit.runner.RunWith;
import org.robolectric.*;
import org.robolectric.annotation.*;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk=28,manifest=Config.NONE,shadows=LanCredentialsTest.KeyFixture.class,instrumentedPackages="com.zhiji.knowledgehub")
@SQLiteMode(SQLiteMode.Mode.LEGACY)
public class LanCredentialsTest {
    // Replace only Keystore access on the JVM. Real AndroidKeyStore hardware,
    // screen transitions and OS invalidation still need an Android device.
    @Implements(value=LanCredentials.class,isInAndroidSdk=false)
    public static class KeyFixture {
        static javax.crypto.SecretKey key;
        static boolean unavailable;
        static int generated;
        static void reset(){key=null;unavailable=false;generated=0;}
        @Implementation public static javax.crypto.SecretKey loadKey(boolean create)throws Exception{
            if(unavailable||key==null&&!create)throw new java.io.IOException("synthetic storage failure");
            if(key==null){
                javax.crypto.KeyGenerator gen=javax.crypto.KeyGenerator.getInstance("AES");
                gen.init(256);
                key=gen.generateKey();
                generated++;
            }
            return key;
        }
    }
    private Context app;
    private SharedPreferences peer, identity;
    @Before public void seed(){
        KeyFixture.reset();
        app=RuntimeEnvironment.getApplication();
        peer=app.getSharedPreferences("lan-peer-v1",Context.MODE_PRIVATE);
        identity=app.getSharedPreferences("lan-identity",Context.MODE_PRIVATE);
        assertTrue(peer.edit().clear().putString("device","fixture").putString("pin","1".repeat(64))
                .putString("host","192.168.1.2").putString("token","synthetic-token").putBoolean("auto",false).commit());
        assertTrue(identity.edit().clear().putString("key","2".repeat(64)).commit());
    }
    @Test public void upgradeLegacyOnStatusWithoutLosingBinding() throws Exception {
        try(SQLiteDatabase db=VaultTest.library()){
            JSONObject status=LanSync.action(app,db,new JSONObject());
            assertEquals("192.168.1.2",status.getString("peer"));
            assertFalse(status.getBoolean("auto"));
            assertFalse(peer.contains("token"));
            assertFalse(identity.contains("key"));
            assertEquals("synthetic-token",LanCredentials.token(peer));
            assertEquals("2".repeat(64),LanCredentials.identity(identity,false));
            assertFalse(status.toString().contains("synthetic-token"));
            assertFalse(peer.getAll().toString().contains("synthetic-token"));
            assertFalse(identity.getAll().toString().contains("2".repeat(64)));
            assertTrue(peer.edit().putString("host","192.168.1.18").putInt("port",38100).commit());
            assertEquals("synthetic-token",LanCredentials.token(peer));
            LanSync.action(app,db,new JSONObject());
            assertEquals(1,KeyFixture.generated);
            LanSync.action(app,db,new JSONObject().put("op","forgetLocal"));
            assertFalse(LanCredentials.paired(peer));
            assertEquals("2".repeat(64),LanCredentials.identity(identity,false));
        }
    }
    @Test public void failedLegacyMigrationRetainsPreviousBindingAndCanRetry()throws Exception{
        KeyFixture.unavailable=true;
        try(SQLiteDatabase db=VaultTest.library()){
            JSONObject status=LanSync.action(app,db,new JSONObject());
            assertTrue(status.getString("notice").contains("凭据不可用"));
            assertFalse(status.getBoolean("peerOnline"));
            assertEquals("2".repeat(64),identity.getString("key",""));
            assertEquals("synthetic-token",peer.getString("token",""));
            assertThrows(LanCredentials.Locked.class,()->LanSync.action(app,db,new JSONObject().put("op","exchange")));
            KeyFixture.unavailable=false;
            LanSync.action(app,db,new JSONObject());
            assertEquals("synthetic-token",LanCredentials.token(peer));
            assertFalse(peer.contains("token"));
            assertFalse(identity.contains("key"));
        }
    }
    @Test public void stagedMigrationRequiresAgreementAndNeverFallsBackToPlaintext()throws Exception{
        LanCredentials.migrate(peer,identity);
        String sealed=peer.getString("token.sealed","");
        // Simulate a crash after the authenticated copy was committed.
        peer.edit().putString("token","synthetic-token").commit();
        LanCredentials.migrate(peer,identity);
        assertFalse(peer.contains("token"));
        assertEquals(sealed,peer.getString("token.sealed",""));
        peer.edit().putString("token","wrong").commit();
        assertThrows(LanCredentials.Locked.class,()->LanCredentials.migrate(peer,identity));
        assertEquals("synthetic-token",LanCredentials.token(peer));
        peer.edit().remove("token.sealed").commit();
        assertThrows(LanCredentials.Locked.class,()->LanCredentials.migrate(peer,identity));
    }
    @Test public void tamperWrongPinAndMissingKeyFailClosed()throws Exception{
        LanCredentials.migrate(peer,identity);
        String sealed=peer.getString("token.sealed","");
        peer.edit().putString("pin","3".repeat(64)).commit();
        assertThrows(LanCredentials.Locked.class,()->LanCredentials.token(peer));
        peer.edit().putString("pin","1".repeat(64)).putString("device","different").commit();
        assertThrows(LanCredentials.Locked.class,()->LanCredentials.token(peer));
        peer.edit().putString("device","fixture").putString("token.sealed",identity.getString("key.sealed","")).commit();
        assertThrows(LanCredentials.Locked.class,()->LanCredentials.token(peer));
        peer.edit().putString("token.sealed",sealed.substring(4)).commit();
        assertThrows(LanCredentials.Locked.class,()->LanCredentials.token(peer));
        peer.edit().putString("token.sealed",sealed).commit();
        KeyFixture.key=null;
        assertThrows(LanCredentials.Locked.class,()->LanCredentials.identity(identity,true));
        assertThrows(LanCredentials.Locked.class,()->LanCredentials.token(peer));
        assertEquals(1,KeyFixture.generated);
        assertEquals(sealed,peer.getString("token.sealed",""));
    }
    @Test public void newDeviceUsesOneIdentityAndRandomNonces()throws Exception{
        assertTrue(peer.edit().clear().commit());
        assertTrue(identity.edit().clear().commit());
        String proof=LanCredentials.identity(identity,true);
        assertEquals(proof,LanCredentials.identity(identity,true));
        assertFalse(identity.contains("key"));
        String pin="1".repeat(64);
        assertTrue(LanCredentials.bind(peer.edit(),pin,"fixture","opaque").putString("device","fixture").putString("pin",pin).commit());
        String sealed=peer.getString("token.sealed","");
        assertTrue(LanCredentials.bind(peer.edit(),pin,"fixture","opaque").commit());
        assertNotEquals(sealed,peer.getString("token.sealed",""));
        assertFalse(peer.contains("token"));
        assertEquals("opaque",LanCredentials.token(peer));
    }
    @Test public void localUnpairDoesNotRecreateUnreadableIdentityOrChangeTimerOwner()throws Exception{
        try(SQLiteDatabase db=VaultTest.library()){
            LanSync.action(app,db,new JSONObject());
            LanSync.set(db,"device","fixture");
            String damaged=identity.getString("key.sealed","").substring(4);
            assertTrue(identity.edit().putString("key.sealed",damaged).commit());
            JSONObject status=LanSync.action(app,db,new JSONObject());
            assertFalse(status.getBoolean("auto"));
            assertTrue(status.getString("notice").contains("凭据不可用"));
            assertThrows(LanCredentials.Locked.class,()->LanSync.action(app,db,new JSONObject().put("op","exchange")));
            assertTrue(LanSync.action(app,db,new JSONObject().put("op","forgetLocal")).getBoolean("localCleared"));
            assertThrows(LanCredentials.Locked.class,()->LanSync.action(app,db,new JSONObject().put("op","pair")));
            assertEquals("fixture",LanSync.get(db,"device",""));
            assertEquals(damaged,identity.getString("key.sealed",""));
            assertEquals(1,KeyFixture.generated);
        }
    }
}
