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
    // Only this test executable redirects the production requests into its ephemeral TLS fixture.
    sealed class Loopback : System.Net.Http.DelegatingHandler {
        readonly int port;
        public Loopback(int value):base(new System.Net.Http.HttpClientHandler{UseProxy=false}){port=value;}
        protected override Task<System.Net.Http.HttpResponseMessage> SendAsync(System.Net.Http.HttpRequestMessage request,System.Threading.CancellationToken cancel){
            if(!request.RequestUri.AbsoluteUri.StartsWith(Updater.Feed,StringComparison.Ordinal))throw new Exception("Unexpected feed");
            request.RequestUri=new UriBuilder(request.RequestUri){Host="127.0.0.1",Port=port}.Uri;
            return base.SendAsync(request,cancel);
        }
    }
    sealed class Legacy : System.Net.Http.HttpMessageHandler {
        readonly string tag;
        public Legacy(string value){tag=value;}
        protected override Task<System.Net.Http.HttpResponseMessage> SendAsync(System.Net.Http.HttpRequestMessage m,System.Threading.CancellationToken t){
            var r=new System.Net.Http.HttpResponseMessage(m.RequestUri.Host=="api.github.com"?System.Net.HttpStatusCode.OK:System.Net.HttpStatusCode.NotFound);
            r.Content=new System.Net.Http.StringContent("{\"tag_name\":\""+tag+"\"}");
            return Task.FromResult(r);
        }
    }
    static void MustFail(Action action){try{action();}catch{return;}throw new Exception("Expected rejection");}
    static int Main(string[] a){
        var u=new Updater(a[0],Product.Pin);var manifest=File.ReadAllBytes(a[1]);
        using(var client=new System.Net.Http.HttpClient(new Offline())){
            var disconnected=new Updater(a[0],Product.Pin,client);MustFail(()=>disconnected.Check(null).GetAwaiter().GetResult());
        }
        using(var old=new System.Net.Http.HttpClient(new Legacy("v0.1.0")))new Updater(a[0],Product.Pin,old).Check(null).GetAwaiter().GetResult();
        using(var missing=new System.Net.Http.HttpClient(new Legacy("v1.0.0")))MustFail(()=>new Updater(a[0],Product.Pin,missing).Check(null).GetAwaiter().GetResult());
        var r=u.Verify(manifest);if(r.version!="0.3.1")return 1;
        var wrong=new Updater(a[0],new string('0',64));MustFail(()=>wrong.Verify(manifest));
        u.Check(a[2]).GetAwaiter().GetResult();if(u.release!=null)return 4;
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
        if(a.Length==5){
            System.Net.ServicePointManager.SecurityProtocol=System.Net.SecurityProtocolType.Tls12;
            System.Net.ServicePointManager.ServerCertificateValidationCallback=(sender,cert,chain,errors)=>{
                using(var bytes=new MemoryStream(cert.GetRawCertData()))return Updater.Hash(bytes)==a[4];
            };
            using(var client=new System.Net.Http.HttpClient(new Loopback(int.Parse(a[3])))){
                var online=new Updater(a[0],Product.Pin,client);
                online.Check(null).GetAwaiter().GetResult();
                long downloaded=0;
                online.Download(null,n=>downloaded=n).GetAwaiter().GetResult();
                using(var locked=online.OpenVerified())if(downloaded!=locked.Length)return 5;
                Console.WriteLine("PASS HTTPS release discovery, signed manifest, download progress and verified installer");
            }
        }
        return 0;
    }
}
