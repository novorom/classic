import unittest
from unittest.mock import Mock,patch
import check_classic_group as c
TOK="2:SYNTHETIC";ENV={"CLASSIC_DEDICATED_TELEGRAM_BOT_TOKEN":TOK};ME={"is_bot":True,"username":c.target.BOT,"id":2}
CHAT={"id":c.target.CHAT,"username":"klassika_roman","type":"supergroup","permissions":{"can_send_videos":True}}
MEMBER={"status":"member","user":{"id":2}}
class ReadinessTests(unittest.TestCase):
 def setUp(self):
  p=patch("socket.socket.connect",side_effect=AssertionError("network forbidden"));p.start();self.addCleanup(p.stop)
 def call(self,results,env=ENV):
  reader=Mock(side_effect=results);messages=[];code=c.run(True,env,reader,messages.append)
  self.assertNotIn(TOK,' '.join(messages));self.assertNotIn(str(c.target.CHAT),' '.join(messages))
  self.assertNotIn('SENSITIVE',' '.join(messages));self.assertTrue(all(x.args[1] in c.METHODS for x in reader.call_args_list))
  return code,' '.join(messages),reader
 def test_group_not_a_channel_and_not_personal_chat(self):
  for typ in ("private","channel"):
   code,msg,r=self.call([ME,{**CHAT,'type':typ}]);self.assertEqual(code,1);self.assertIn("group_mismatch",msg);self.assertEqual(r.call_count,2)
 def test_ordinary_member_enough(self):
  code,msg,r=self.call([ME,CHAT,MEMBER]);self.assertEqual(code,0);self.assertIn("rights_observed_no_post",msg)
  self.assertEqual([x.args[1] for x in r.call_args_list],["getMe","getChat","getChatMember"])
  self.assertEqual(r.call_args.args[2],{'chat_id':c.target.CHAT,'user_id':2})
 def test_restricted_allowed(self):
  self.assertEqual(self.call([ME,CHAT,{**MEMBER,'status':'restricted','is_member':True,'can_send_videos':True}])[0],0)
 def test_denied_and_unknown(self):
  for rights,expect in [(False,1),(None,2)]:
   self.assertEqual(self.call([ME,{**CHAT,'permissions':{'can_send_videos':rights}},MEMBER])[0],expect)
 def test_no_membership(self):
  for role in ('left','kicked'):
   self.assertIn("bot_not_member",self.call([ME,CHAT,{**MEMBER,'status':role}])[1])
 def test_separate_credential(self):
  code,msg,r=self.call([],{"CLASSIC_TELEGRAM_BOT_TOKEN":TOK,"TELEGRAM_CHAT_ID":"SENSITIVE"});self.assertEqual(code,2);r.assert_not_called()
 def test_unknown_and_sensitive_error(self):
  code,msg,r=self.call([ME,RuntimeError('SENSITIVE'+TOK)]);self.assertEqual(code,2);self.assertEqual(r.call_count,2)
 def test_wrong_bot_and_chat(self):
  self.assertIn('bot_mismatch',self.call([{**ME,'username':'wrong_bot'}])[1])
  self.assertIn('group_mismatch',self.call([ME,{**CHAT,'username':'othergroup'}])[1])
 def test_offline(self):
  r=Mock();out=[];self.assertEqual(c.run(False,{},r,out.append),0);r.assert_not_called();self.assertIn("Offline",out[0])
 def test_transport_refuses_sends(self):
  with patch.object(c.target,"telegram") as api,self.assertRaises(ValueError):c.read(TOK,"sendMessage")
  api.assert_not_called()
if __name__=='__main__':unittest.main()
