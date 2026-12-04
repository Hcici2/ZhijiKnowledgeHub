using System;
using System.IO;
using System.Threading.Tasks;
using System.Security.Cryptography;
internal static class VerifyTest {
    sealed class Offline : System.Net.Http.HttpMessageHandler {
        protected override Task<System.Net.Http.HttpResponseMessage> SendAsync(System.Net.Http.HttpRequestMessage m,System.Threading.CancellationToken t){
            throw new System.Net.Http.HttpRequestException("Offline test");
        }
    }
    static void MustFail(Action action){try{action();}catch{return;}throw new Exception("Expected rejection");}
    static int Main(string[] a){
        var u=new Updater(a[0],Product.Pin);var manifest=File.ReadAllBytes(a[1]);
        using(var client=new System.Net.Http.HttpClient(new Offline())){
            var disconnected=new Updater(a[0],Product.Pin,client);MustFail(()=>disconnected.Check(null).GetAwaiter().GetResult());
        }
        var r=u.Verify(manifest);if(r.version!="0.3.1")return 1;
        var wrong=new Updater(a[0],new string('0',64));MustFail(()=>wrong.Verify(manifest));
        MustFail(()=>u.Verify(File.ReadAllBytes(a[2])));
        byte[] broken=(byte[])manifest.Clone();broken[broken.Length-5]^=1;MustFail(()=>u.Verify(broken));
        u.Check(a[1]).GetAwaiter().GetResult();u.Download(a[1],null).GetAwaiter().GetResult();
        using(var f=u.OpenVerified()){if(f.Length!=r.size)return 2;}
        var pkg=Path.Combine(u.cache,Updater.Package);
        using(var f=File.OpenWrite(pkg)){f.WriteByte(0);}
        MustFail(()=>{using(var f=u.OpenVerified()){}});
        u.Download(a[1],null).GetAwaiter().GetResult();
        string local=Path.Combine(a[0],"interrupted");Directory.CreateDirectory(local);
        File.Copy(a[1],Path.Combine(local,"zhiji-release.p7m"));File.WriteAllBytes(Path.Combine(local,Updater.Package),new byte[12]);
        MustFail(()=>u.Download(Path.Combine(local,"zhiji-release.p7m"),null).GetAwaiter().GetResult());
        if(File.Exists(Path.Combine(u.cache,"download.partial")))return 3;
        using(var f=u.OpenVerified())Console.WriteLine("PASS pinned signature, version, digest, interrupted transfer, retry and cache preservation");
        return 0;
    }
}
