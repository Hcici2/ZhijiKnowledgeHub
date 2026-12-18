using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Threading.Tasks;
using System.Windows.Forms;
using System.Web.Script.Serialization;

internal sealed class UpdatePrefs { public bool check {get;set;} public bool download {get;set;} public UpdatePrefs(){check=true;} }
internal sealed class UpgradePanel:Form {
    readonly Updater updater;
    readonly Func<FileStream,Action<string>,Task> install;
    readonly TextBox log=new TextBox{Multiline=true,ReadOnly=true,Dock=DockStyle.Fill,ScrollBars=ScrollBars.Vertical};
    readonly Label status=new Label{Dock=DockStyle.Bottom,Height=46};
    readonly ProgressBar progress=new ProgressBar{Dock=DockStyle.Bottom};
    readonly FlowLayoutPanel actions=new FlowLayoutPanel{Dock=DockStyle.Bottom,Height=85};
    readonly CheckBox check=new CheckBox{Text="自动检查更新",AutoSize=true},download=new CheckBox{Text="自动下载",AutoSize=true};
    readonly System.Windows.Forms.Timer timer=new System.Windows.Forms.Timer{Interval=60000};
    string offline;readonly string prefsFile;bool busy,initializing=true;
    internal UpgradePanel(string profile,Func<FileStream,Action<string>,Task> apply){
        updater=new Updater(profile,Product.Pin);install=apply;Text="关于知己 · 软件更新";Width=540;Height=385;
        StartPosition=FormStartPosition.CenterParent;
        string cfg=Path.Combine(profile,"config");Directory.CreateDirectory(cfg);prefsFile=Path.Combine(cfg,"updates.json");
        var prefs=new UpdatePrefs();try{if(File.Exists(prefsFile))prefs=new JavaScriptSerializer().Deserialize<UpdatePrefs>(File.ReadAllText(prefsFile));}catch(ArgumentException){}
        check.Checked=Updater.OnlineEnabled && prefs.check;download.Checked=Updater.OnlineEnabled && prefs.download;
        Controls.Add(log);Controls.Add(actions);Controls.Add(progress);Controls.Add(status);
        var heading=new Label{Text="知己   "+Product.Version, Dock=DockStyle.Top,Height=46,Font=new Font(SystemFonts.MessageBoxFont.FontFamily,16)};Controls.Add(heading);
        log.Text="新版本安装前会备份资料。升级中断后重新打开知己恢复。个人资料和安装文件分别保存。";
        if(Updater.OnlineEnabled) Button("检查更新",async()=>{offline=null;await Check();});
        else log.Text="隔离候选版不连接正式更新渠道。仅可使用对应测试证书签名的离线更新清单。";
        Button("选离线更新清单",async()=>{using(var d=new OpenFileDialog{Filter="签名更新清单|*.p7m"})if(d.ShowDialog(this)==DialogResult.OK){offline=d.FileName;await Check();}});
        Button("下载或重试",Download);Button("安装更新",async()=>{using(var f=updater.OpenVerified())await install(f,Report);});
        Button("稍后",()=>{Hide();return Task.FromResult(0);});
        if(Updater.OnlineEnabled){actions.Controls.Add(check);actions.Controls.Add(download);}
        check.CheckedChanged+=(s,e)=>Save();download.CheckedChanged+=(s,e)=>Save();initializing=false;
        FormClosing+=(s,e)=>{if(e.CloseReason==CloseReason.UserClosing){e.Cancel=true;Hide();}};
        timer.Tick+=async(s,e)=>{timer.Interval=86400000;if(check.Checked&&!busy){offline=null;await Run(Check);}};
        Report("当前版本 "+Product.Version);
    }
    void Save(){if(initializing)return;var json=new JavaScriptSerializer().Serialize(new UpdatePrefs{check=check.Checked,download=download.Checked});
        string tmp=prefsFile+".tmp";File.WriteAllText(tmp,json);if(File.Exists(prefsFile))File.Replace(tmp,prefsFile,null);else File.Move(tmp,prefsFile);}
    internal void Schedule(){if(Updater.OnlineEnabled)timer.Start();}
    internal void ShowPanel(Form parent){if(!Visible)Show(parent);Activate();}
    void Report(string msg){status.Text=msg;}
    async Task Run(Func<Task> fn){if(busy)return;busy=true;actions.Enabled=false;try{await fn();}catch(Exception e){Report("未完成："+e.Message);}finally{busy=false;actions.Enabled=true;}}
    void Button(string text,Func<Task> fn){var b=new Button{Text=text,AutoSize=true};b.Click+=async(s,e)=>await Run(fn);actions.Controls.Add(b);}
    async Task Check(){Report(Updater.OnlineEnabled?"正在核实正式版本及发布签名…":"正在核对候选版本和测试签名…");updater.release=null;await updater.Check(offline);
        var r=updater.release;if(r==null){log.Text="当前版本 "+Product.Version;Report("当前已是最新版本");return;}log.Text=r.version+"  ·  "+r.size.ToString("N0")+" 字节\r\n\r\n"+r.notes;Report(Updater.OnlineEnabled?"发布者签名已验证":"候选版测试签名已验证");if(download.Checked)await Download();}
    async Task Download(){progress.Value=0;await updater.Download(offline,n=>{progress.Value=(int)(100*n/updater.release.size);Report("下载 "+progress.Value+"%");});Report("安装包已校验，可以稍后安装");}
    protected override void Dispose(bool disposing){if(disposing)timer.Dispose();base.Dispose(disposing);}
}
