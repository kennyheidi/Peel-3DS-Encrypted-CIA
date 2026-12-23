// SPDX-License-Identifier: GPL-3.0-or-later
// Included in View. Package names are labels, never interpreted as commands.
void installList(const Labels& words,const Catalog& m) {
    auto tr=[&](peel::Text t){return t.get(words.lang);};
    int count=int(m.visible.size()), start=m.cursor/m.rows*m.rows;
    resetTitles(count?m.index():-1);
    textAt(0,tr({"CIA installer","CIA 설치","安装 CIA","安裝 CIA"}),PEEL_EDGE,22,PEEL_HEADING,gold,350);
    textAt(0,std::to_string(count)+" CIA",380,26,18,muted,230,2);
    if(!count) {
        mark(0,280,140,80,MARK_INSTALL,gold);
        textAt(0,tr({"No CIA packages","설치 파일이 없습니다","没有安装包","沒有安裝包"}),22,263,25,paper,596,1);
        textAt(1,tr({"Put your CIA files in roms/3ds on either card.","SD 카드의 roms/3ds 폴더에 CIA 파일을 넣으세요.","将 CIA 放入任一张卡的 roms/3ds。","將 CIA 放入任一張卡的 roms/3ds。"}),22,203,17,paper,596,1);
    }
    for(int i=0;i<m.rows && start+i<count;++i) {
        int j=start+i;
        bool on=j==m.cursor;
        const Item& game=m.games[m.visible[j]];
        const auto &p=m.details[i];
        string kind=p.kind==InstallInfo::Base?tr({"Game","본편","本体","本體"}):
            p.kind==InstallInfo::Update?tr({"Update","업데이트","更新","更新"}):
            p.kind==InstallInfo::AddOn?"DLC":tr({"Unknown","확인 필요","未知","未知"});
        auto ver=[](int n){return n<0?string("—"):"v"+std::to_string(n);};
        string status=p.kind==InstallInfo::Unknown?tr({"Check file","파일 확인","检查文件","檢查檔案"}):
            p.encrypted?tr({"Encrypted","암호화","已加密","已加密"}):
            p.current<0?ver(p.version):
            p.version==p.current?tr({"Installed","설치됨","已安装","已安裝"}):
            p.version<p.current?tr({"Older","이전 버전","旧版本","舊版本"}):tr({"Newer","새 버전","新版本","新版本"});
        int y=88+i*60;
        box(1,22,y,596,54,12,on?gold:0x24252d);
        textAt(1,kind,27,y+15,16,on?ink:gold,95,1);
        textAt(1,game.title,130,y+13,18,on?ink:paper,345);
        textAt(1,status,480,y+15,16,on?ink:muted,120,2);
        if(!on)continue;
        title(0,game.title,PEEL_EDGE,75,PEEL_HEADING,PEEL_INNER,paper,ink);
        textAt(0,game.source,22,118,16,muted,596);
        string labels[]={tr({"Package","설치 종류","类型","類型"}),"Title ID",
            tr({"File version","파일 버전","文件版本","檔案版本"}),tr({"Installed version","설치된 버전","已安装版本","已安裝版本"})};
        string detail[]={kind,p.id.empty()?"—":p.id,ver(p.version),ver(p.current)};
        for(int r=0;r<4;r++){
            box(0,22,165+r*53,596,46,10,0x24252d);
            textAt(0,labels[r],40,176+r*53,17,muted,246);
            textAt(0,detail[r],285,176+r*53,18,paper,313,2);
        }
        textAt(0,tr({"Only your own dumps. Encrypted CIA needs keys in Azahar/sysdata.","직접 덤프한 파일만 지원합니다. 암호화된 CIA는 Azahar/sysdata의 키가 필요합니다.","仅支持自行导出的文件。加密 CIA 需要 Azahar/sysdata 中的密钥。","僅支援自行匯出的檔案。加密 CIA 需要 Azahar/sysdata 中的金鑰。"}),18,399,16,gold,604,1);
        if(p.encrypted) textAt(0,ciaEncryptionHint(words,"encrypted_tmd"),18,435,16,muted,604,1);
        else textAt(0,tr({"Original files stay here. Installed games appear in the All tab.","원본은 여기에 남고 설치한 본편은 전체 탭에 표시됩니다.","保留原文件，安装后本体显示在「全部」中。","保留原檔案，安裝後本體顯示在「全部」中。"}),18,435,16,muted,604,1);
    }
    cardButton(22,410,140,60,"B",tr({"Back","뒤로","返回","返回"}));
    if(count){
        textAt(1,"‹      "+std::to_string(start/m.rows+1)+" / "+std::to_string((count+m.rows-1)/m.rows)+"      ›",178,425,20,paper,242,1);
        cardButton(440,410,178,60,"A",tr({"Review","상세 확인","查看","查看"}),true);
    }
}
