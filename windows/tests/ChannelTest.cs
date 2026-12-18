// Exercise the updater with a transport that cannot reach a network.
using System;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Threading;
using System.Threading.Tasks;

internal static class ChannelTest {
    sealed class Probe : HttpMessageHandler {
        public int requests;
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage req,CancellationToken cancel){
            requests++;
            if (!req.RequestUri.AbsoluteUri.StartsWith(Updater.Feed,StringComparison.Ordinal))
                throw new InvalidOperationException("Unexpected feed");
            return Task.FromResult(new HttpResponseMessage(HttpStatusCode.ServiceUnavailable));
        }
    }
    static void Rejected(Action action){
        try{action();}catch{return;}
        throw new Exception("Expected refusal");
    }
    static void Main(string[] args){
        var probe=new Probe();
        using(var http=new HttpClient(probe)){
            var client=new Updater(args[0],Product.Pin,http);
            Rejected(()=>client.Check(null).GetAwaiter().GetResult());
            client.release=new ReleaseInfo{size=1,sha256=new string('0',64)};
            Rejected(()=>client.Download(null,null).GetAwaiter().GetResult());
            Console.WriteLine("Isolated={0}, captured HTTP requests={1}",Product.IsolatedOnly,probe.requests);
            if(probe.requests!=(Product.IsolatedOnly ? 0 : 2)) Environment.Exit(3);
            if(args.Length==2){
                var signed=File.ReadAllBytes(args[1]);
                if(Product.IsolatedOnly)client.Verify(signed);
                else Rejected(()=>client.Verify(signed));
                signed[signed.Length-5]^=1;
                Rejected(()=>client.Verify(signed));
                Console.WriteLine("PASS offline signer boundary and corrupted manifest refusal");
            }
        }
    }
}
