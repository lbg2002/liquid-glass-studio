import {safeCoverUri} from '../extension/island/bridge/coverUri.js';
function ok(v,m){if(!v)throw Error(m);}
ok(safeCoverUri('file:///home/user/My%20cover.png'),'local cover');
for(const s of ['https://example.org/a','file://server/path','file:///a");color:red;','file:///a\\b','file:///a\nb','file:///a%00b','file:///x%xx','file:///a?x','file:///a#x','file:///'+ 'x'.repeat(4096)])ok(!safeCoverUri(s),'rejected URI');
print('REVIEW_COVER_OK');
