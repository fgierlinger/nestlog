import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from tests.test_houses import add

pytestmark = pytest.mark.django_db


def png(name="haus.png", color="green"):
    buffer = io.BytesIO()
    Image.new("RGB", (8, 6), color).save(buffer, "PNG")
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png")


def upload(client, house, file):
    return client.post(f"{house}photo/", {"photo": file})


def test_uploaded_photo_is_shown_in_the_list_and_served(alex):
    house = add(alex)["Location"]

    response = upload(alex, house, png())

    assert response.status_code == 302
    assert response["Location"] == house
    assert f'src="{house}photo/?v=' in alex.get("/").text
    served = alex.get(f"{house}photo/")
    assert served.status_code == 200
    assert served["Content-Type"] == "image/png"
    assert Image.open(io.BytesIO(b"".join(served.streaming_content))).size == (8, 6)


def test_photo_is_private(alex, client):
    house = add(alex)["Location"]
    upload(alex, house, png())
    alex.logout()

    response = client.get(f"{house}photo/")

    assert response.status_code == 302
    assert response["Location"].startswith("/login/")


def test_a_file_that_is_not_an_image_is_refused(alex):
    house = add(alex)["Location"]

    response = upload(alex, house, SimpleUploadedFile("expose.png", b"%PDF-1.7 not an image"))

    assert response.status_code == 200
    assert "Upload a valid image." in response.text
    assert alex.get(f"{house}photo/").status_code == 404


def test_new_photo_replaces_the_old_one(alex, data_dir):
    house = add(alex)["Location"]
    upload(alex, house, png("first.png"))

    upload(alex, house, png("second.png", color="red"))

    served = alex.get(f"{house}photo/")
    pixel = Image.open(io.BytesIO(b"".join(served.streaming_content))).getpixel((0, 0))
    assert pixel == (255, 0, 0)
    assert len(list((data_dir / "photos").iterdir())) == 1


def test_house_without_photo_has_a_placeholder(alex):
    add(alex)

    assert "<img" not in alex.get("/").text
