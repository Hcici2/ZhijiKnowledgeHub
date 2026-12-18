using System;
using System.IO;
using System.Text;
using System.Collections.Generic;
using System.Diagnostics;
using System.Net;
using System.Net.Http;
using System.Security.Cryptography;
using System.Security.Cryptography.Pkcs;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

// The signature covers the version, changelog, exact size and package digest together.
internal sealed class ReleaseInfo {
    public string version {get;set;}
    public string notes {get;set;}
    public string sha256 {get;set;}
    public long size {get;set;}
}
internal sealed class Updater {
    internal const string Feed="https://github.com/Hcici2/ZhijiKnowledgeHub/releases/latest/download/";
    internal static bool OnlineEnabled { get { return !Product.IsolatedOnly; } }
    static void RequireSource(string offline) {
        if(!OnlineEnabled && String.IsNullOrEmpty(offline))
            throw new InvalidOperationException("隔离候选版仅接受测试证书签名的离线更新。");
    }
    internal const string Package="Zhiji-Setup-x64.exe";
    // The framework compiler targets legacy defaults. GitHub Releases requires modern TLS.
    static Updater(){ServicePointManager.SecurityProtocol=SecurityProtocolType.Tls12;}
    static readonly HttpClient transport=new HttpClient { Timeout=TimeSpan.FromMinutes(4) };
    readonly HttpClient http;
    internal readonly string cache;
    readonly string pin;
    internal ReleaseInfo release;
    internal Updater(string profile,string fingerprint, HttpClient testTransport=null) {
        http=testTransport??transport;
        cache=Path.Combine(profile,"updates"); pin=fingerprint;
        Directory.CreateDirectory(cache);
    }
    internal static string Hash(Stream s) {
        using(var sha=SHA256.Create()) return BitConverter.ToString(sha.ComputeHash(s)).Replace("-","").ToLowerInvariant();
    }
    internal ReleaseInfo Verify(byte[] signed) {
        if(signed.Length>262144) throw new InvalidDataException("版本信息过大");
        var cms=new SignedCms(); cms.Decode(signed);
        if(cms.SignerInfos.Count!=1) throw new InvalidDataException("版本签名无效");
        var signer=cms.SignerInfos[0];
        if(signer.Certificate==null || signer.DigestAlgorithm.Value!="2.16.840.1.101.3.4.2.1") throw new CryptographicException("签名证书或算法不匹配");
        using(var cert=new MemoryStream(signer.Certificate.RawData))
            if(Hash(cert)!=pin) throw new CryptographicException("发布者签名不受信任");
        cms.CheckSignature(true);
        var info=new JavaScriptSerializer().Deserialize<ReleaseInfo>(Encoding.UTF8.GetString(cms.ContentInfo.Content));
        Version version;
        if(info==null || !Version.TryParse(info.version,out version) ||
           info.size<=0 || info.size>536870912 || !System.Text.RegularExpressions.Regex.IsMatch(info.sha256??"","^[0-9a-f]{64}$"))
            throw new InvalidDataException("没有适用的新版本，或版本信息无效");
        return info;
    }
    private sealed class ReleaseTag { public string tag_name {get;set;} }
    async Task<bool> LegacyFeedIsCurrent() {
        // Older public releases predate signed update assets. A newer missing asset is a publishing error.
        using(var request=new HttpRequestMessage(HttpMethod.Get,"https://api.github.com/repos/Hcici2/ZhijiKnowledgeHub/releases/latest")){
            request.Headers.UserAgent.ParseAdd("Zhiji-Desktop/"+Product.Version);
            using(var response=await http.SendAsync(request,HttpCompletionOption.ResponseHeadersRead)){
                response.EnsureSuccessStatusCode();
                using(var input=await response.Content.ReadAsStreamAsync())
                using(var buffer=new MemoryStream()){
                    await Copy(input,buffer,262144,null);
                    var tag=new JavaScriptSerializer().Deserialize<ReleaseTag>(Encoding.UTF8.GetString(buffer.ToArray()));
                    Version published;
                    return tag!=null && Version.TryParse((tag.tag_name??"").TrimStart('v'),out published) && published<=new Version(Product.Version);
                }
            }
        }
    }
    internal async Task Check(string offline) {
        release=null;
        RequireSource(offline);
        byte[] bytes;
        if(offline!=null) bytes=File.ReadAllBytes(offline);
        else {
            using(var response=await http.GetAsync(Feed+"zhiji-release.p7m",HttpCompletionOption.ResponseHeadersRead)){
                if(response.StatusCode==HttpStatusCode.NotFound && await LegacyFeedIsCurrent()){release=null;return;}
                response.EnsureSuccessStatusCode();
                using(var input=await response.Content.ReadAsStreamAsync())
                using(var buf=new MemoryStream()){await Copy(input,buf,262144,null);bytes=buf.ToArray();}
            }
        }
        var verified=Verify(bytes);
        release=new Version(verified.version)>new Version(Product.Version)?verified:null;
        if(release==null)return;
        string temp=Path.Combine(cache,"release.tmp"); File.WriteAllBytes(temp,bytes);
        Replace(temp,Path.Combine(cache,"release.p7m"));
    }
    static void Replace(string src,string dst){if(File.Exists(dst)) File.Replace(src,dst,null);else File.Move(src,dst);}
    internal static async Task Copy(Stream input,Stream output,long limit,Action<long> progress) {
        byte[] buf=new byte[65536]; long total=0;int n;
        while((n=await input.ReadAsync(buf,0,buf.Length))>0){
            total+=n;if(total>limit)throw new InvalidDataException("文件超过签名声明的大小");
            await output.WriteAsync(buf,0,n);if(progress!=null)progress(total);
        }
    }
    internal async Task Download(string offline,Action<long> progress) {
        RequireSource(offline);
        var r=release;if(r==null)throw new InvalidOperationException("请先检查版本");
        string tmp=Path.Combine(cache,"download.partial");
        try {
            using(var dst=File.Create(tmp)){
                if(offline!=null){using(var src=File.OpenRead(Path.Combine(Path.GetDirectoryName(offline),Package)))await Copy(src,dst,r.size,progress);}
                else using(var response=await http.GetAsync(Feed+Package,HttpCompletionOption.ResponseHeadersRead)){
                    response.EnsureSuccessStatusCode();using(var src=await response.Content.ReadAsStreamAsync())await Copy(src,dst,r.size,progress);
                }
            }
            using(var f=File.OpenRead(tmp)) ValidateFile(f,r);
            Replace(tmp,Path.Combine(cache,Package));
        }finally{if(File.Exists(tmp))File.Delete(tmp);}
    }
    static void ValidateFile(FileStream f,ReleaseInfo r){if(f.Length!=r.size || Hash(f)!=r.sha256)throw new InvalidDataException("安装包大小或 SHA-256 不符");}
    internal FileStream OpenVerified(){
        var r=Verify(File.ReadAllBytes(Path.Combine(cache,"release.p7m")));
        if(new Version(r.version)<=new Version(Product.Version))throw new InvalidDataException("当前已是最新版本");
        var f=File.Open(Path.Combine(cache,Package),FileMode.Open,FileAccess.Read,FileShare.Read);
        try{ValidateFile(f,r);return f;}catch{f.Dispose();throw;}
    }
}
