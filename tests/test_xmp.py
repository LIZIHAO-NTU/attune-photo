from photoassist.xmp import read_rating, write_rating

LR = """<x:xmpmeta xmlns:x="adobe:ns:meta/">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about="" xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/"
    crs:Exposure2012="+0.35" crs:Temperature="5200">
  </rdf:Description>
 </rdf:RDF>
</x:xmpmeta>"""


def test_new_sidecar_in_export_dir(tmp):
    photo = tmp / "cam" / "DSC_0001.NEF"
    p = write_rating(photo, 4, "Green", out_dir=tmp / "export")
    assert p == tmp / "export" / "DSC_0001.xmp"
    assert read_rating(p) == 4
    assert not (tmp / "cam").exists()           # 原文件夹没有被碰


def test_update_keeps_lightroom_settings(tmp):
    x = tmp / "DSC_0002.xmp"
    x.write_text(LR, "utf-8")
    write_rating(tmp / "DSC_0002.NEF", 5)
    t = x.read_text("utf-8")
    assert 'crs:Exposure2012="+0.35"' in t and 'crs:Temperature="5200"' in t
    assert read_rating(x) == 5
    write_rating(tmp / "DSC_0002.NEF", 2)
    assert read_rating(x) == 2 and x.read_text("utf-8").count("xmp:Rating") == 1
