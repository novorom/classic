import unittest,json
from unittest.mock import Mock,patch
from scripts import telegram_readonly as d
T='1234:ONLY_SYNTHETIC'; C='-12345'; B=1234
ENV={'CLASSIC_TELEGRAM_BOT_TOKEN':T,'TELEGRAM_CHAT_ID':C}
class Checks(unittest.TestCase):
 def setUp(self):
  self.network=patch('socket.create_connection',side_effect=AssertionError('network forbidden'));self.network.start();self.addCleanup(self.network.stop)
 def call(self,chat=None,member=None,failure=None):
  r=Mock()
  def serve(method,params):
   if failure and method==failure[0]:raise failure[1]
   if method=='getMe':return {'id':B,'is_bot':True}
   if method=='getChat':return {'id':int(C),'type':'supergroup',**(chat or {})}
   if method=='getChatMember':
    self.assertEqual(params,{'chat_id':int(C),'user_id':B});return {'user':{'id':B},'status':'member',**(member or {})}
   self.fail('unexpected method')
  r.read.side_effect=serve;log=[]
  code=d.run(True,ENV,lambda t:r,log.append);result=' '.join(log)
  for secret in (T,C,'SECRETDETAIL','https://'):self.assertNotIn(secret,result)
  self.assertTrue(all(c.args[0] in d.METHODS for c in r.read.mock_calls))
  return code,result,[c.args[0] for c in r.read.mock_calls]
 def test_private(self):
  self.assertEqual(self.call({'type':'private'})[::2],(2,['getMe','getChat']))
 def test_group_ok(self):
  self.assertEqual(self.call({'permissions':{'can_send_videos':True}})[0],0)
 def test_channel(self):
  self.assertIn('insufficient_rights',self.call({'type':'channel'},{'status':'administrator','can_post_messages':False})[1])
  self.assertEqual(self.call({'type':'channel'},{'status':'administrator','can_post_messages':True})[0],0)
 def test_kicked(self):
  self.assertIn('kicked',self.call(member={'status':'kicked'})[1])
 def test_blocked(self):
  self.assertIn('blocked',self.call(failure=('getChat',d.classify(403,{'description':'Forbidden: bot was blocked by the user SECRETDETAIL'},'getChat')))[1])
 def test_restricted(self):
  self.assertIn('insufficient_rights',self.call(member={'status':'restricted','is_member':True,'can_send_videos':False})[1])
 def test_roles_unknown(self):
  self.assertIn('rights_unknown',self.call()[1]);self.assertIn('not_member',self.call(member={'status':'left'})[1])
 def test_wrong_recipient(self):
  self.assertIn('target_mismatch',self.call({'id':75})[1]);self.assertIn('target_mismatch',self.call(member={'user':{'id':100}})[1])
 def test_missing_offline(self):
  r=Mock();out=[];self.assertEqual(d.run(False,ENV,r,out.append),0);self.assertEqual(d.run(True,{},r,out.append),1);r.assert_not_called()
 def test_unknown_error_redacted(self):
  r=Mock(side_effect=RuntimeError(T+' '+C+' SECRETDETAIL'));log=[];self.assertEqual(d.run(True,ENV,r,log.append),1)
  self.assertIn('unexpected',' '.join(log));self.assertNotIn(T,' '.join(log))
 def test_http_and_allowlist(self):
  for status,payload,want in [(403,{'description':'SECRETDETAIL'},'access_denied'),(403,{'description':'Forbidden: bot was kicked'},'kicked'),(500,{},'http_error'),(401,{},'bad_token'),(429,{},'rate_limited'),(400,{'description':'Bad Request: chat not found'},'chat_unavailable')]:
   with self.subTest(want=want):
    conn=Mock();resp=conn.return_value.getresponse.return_value;resp.status=status;resp.read.return_value=json.dumps(payload).encode()
    client=d.Reader(T,conn)
    with self.assertRaises(d.Problem) as e:client.read('getChat',{})
    self.assertEqual(e.exception.code,want);self.assertNotIn(T,str(e.exception))
  conn=Mock()
  with self.assertRaises(d.Problem):d.Reader(T,conn).read('notARead',{})
  conn.assert_not_called()
 def test_redirect(self):
  conn=Mock();conn.return_value.getresponse.return_value.status=302
  with self.assertRaises(d.Problem) as e:d.Reader(T,conn).read('getMe',{})
  self.assertEqual(e.exception.code,'redirect_refused');self.assertEqual(conn.call_count,1)
if __name__=='__main__':unittest.main()
