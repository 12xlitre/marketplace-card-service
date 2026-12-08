from io import BytesIO
import json
import unittest
from unittest.mock import patch

import server
import test_ozon_seller_cards as fixtures


class SelectedCardCompositionTest(unittest.TestCase):
    setUp = fixtures.OzonSyncTest.setUp
    tearDown = fixtures.OzonSyncTest.tearDown

    def create_ozon(self, identifiers):
        credentials = {**self.credentials, "clientId": "456"}
        portal_id, _ = server.create_connected_ozon_portal(
            "Selected Ozon", "selected", self.owner, {"lead": "owner", "tech": "reader"},
            credentials, manual_source=f"Ozon SKU / offer ID: {identifiers}",
        )
        return portal_id

    def create_wb(self, snapshot):
        return server.create_connected_wb_portal(
            "Selected WB", "Wildberries", "selected", "owner", {"lead": "owner"},
            "fixture-wb-key-order-123456789", snapshot, selected_nm_ids=["123"],
        )

    def change_cards(self, portal_id, add_ids="", remove_keys=()):
        return server.update_portal_selected_cards(
            portal_id, {"addIds": add_ids, "removeKeys": list(remove_keys)}, self.owner,
        )

    def post_composition(self, portal_id, payload, login):
        with server.connect_db() as db:
            user_id = db.execute("SELECT id FROM users WHERE login = ?", (login,)).fetchone()[0]
            token = server.create_session(db, user_id)
        body = json.dumps(payload).encode()
        request = (
            f"POST /api/portals/{portal_id}/selected-cards HTTP/1.1\r\n"
            f"Cookie: {server.SESSION_COOKIE}={token}\r\n"
            f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n"
        ).encode()
        handler = object.__new__(server.OpticardsHandler)
        handler.client_address = ("127.0.0.1", 0)
        handler.rfile = BytesIO(request + body)
        handler.wfile = BytesIO()
        handler.handle_one_request()
        headers, result = handler.wfile.getvalue().split(b"\r\n\r\n", 1)
        return int(headers.split()[1]), json.loads(result)

    def test_existing_ozon_cabinet_replaces_sku_and_keeps_history_on_refresh(self):
        self.mock.side_effect = fixtures.fake_api([fixtures.product(1), fixtures.product(2), fixtures.product(3)])
        portal_id = self.create_ozon("1001, 1002")
        with server.connect_db() as db:
            db.execute("UPDATE portals SET selected_ids_json = '[]' WHERE id = ?", (portal_id,))
        draft = server.save_ozon_semantic_draft(portal_id, {"cardKey": "1001", "final": ["мёд"]}, self.owner)
        server.save_ozon_tasks(portal_id, {"tasks": [{"id": "old-task", "cardKey": "1001"}]}, self.owner)

        status, result = self.post_composition(portal_id, {"addIds": "offer-3", "removeKeys": ["1001"]}, "owner")

        self.assertEqual(status, 200, result)
        self.assertEqual((result["added"], result["removed"]), (1, 1))
        self.assertTrue(result["portal"]["canEditSelectedCards"])
        self.assertEqual({card["sku"] for card in result["portal"]["realCards"]}, {"1002", "1003"})
        self.assertEqual(json.loads(server.get_portal_row(portal_id)["selected_ids_json"]), ["2", "3"])

        with self.assertRaisesRegex(server.SelectedCardsError, "selected_cards_changed"):
            server.save_ozon_mpstats_cards(portal_id, self.owner, [{"id": "1001", "title": "Старый товар"}])
        self.mock.side_effect = fixtures.fake_api([
            fixtures.product(1), fixtures.product(2, sku=5002), fixtures.product(3),
        ])
        refreshed = server.refresh_ozon_seller_cards(portal_id, self.owner)
        self.assertEqual({card["sku"] for card in refreshed["portal"]["realCards"]}, {"5002", "1003"})
        self.assertEqual(server.get_ozon_semantic_draft(portal_id, "1001", self.owner), draft)
        self.assertEqual([task["id"] for task in server.list_ozon_tasks(portal_id, self.owner)["tasks"]], ["old-task"])

    def test_ozon_missing_addition_aborts_the_whole_replacement(self):
        portal_id = self.create_ozon("1001")
        self.mock.side_effect = fixtures.fake_api([fixtures.product(1), fixtures.product(2)])
        before = dict(server.get_portal_row(portal_id))

        status, result = self.post_composition(portal_id, {"addIds": "1002, 9999", "removeKeys": ["1001"]}, "owner")

        self.assertEqual(status, 409, result)
        self.assertEqual(result["error"], "selected_cards_not_found")
        self.assertEqual(result["missingIds"], ["9999"])
        self.assertEqual(dict(server.get_portal_row(portal_id)), before)

    def test_wb_replacement_keeps_selection_through_refresh_and_token_rotation(self):
        snapshot = {"cards": [{"nmID": 123}, {"nmID": 456, "stock": 0}, {"nmID": 789}], "stats": {}}
        portal_id = self.create_wb(snapshot)
        server.save_card_draft(portal_id, "123", "123", "old-item", {}, self.owner)
        draft = server.get_card_draft(portal_id, "123", self.owner)

        with patch.object(server, "fetch_wb_cards", return_value=snapshot) as fetch:
            result = self.change_cards(portal_id, "https://www.wildberries.ru/catalog/456/detail.aspx", ["123"])
            self.assertEqual(fetch.call_args.args[0], "fixture-wb-key-order-123456789")
            self.assertEqual(fetch.call_args.kwargs["selected_nm_ids"], ["456"])
            refreshed = server.fetch_wb_cards_for_portal("fixture-wb-key-order-123456789", portal_id)
            self.assertEqual([card["nmID"] for card in refreshed["cards"]], [456])

        self.assertEqual((result["added"], result["removed"]), (1, 1))
        self.assertEqual(result["portal"]["selectedNmIds"], ["456"])
        self.assertEqual([card["nmID"] for card in result["portal"]["realCards"]], [456])
        self.assertEqual(result["portal"]["realCards"][0]["stock"], 0)
        server.update_portal_sync_stats(portal_id, snapshot)
        row = server.replace_wb_token_for_portal(portal_id, "replacement-seller-key-123456789", snapshot)
        self.assertEqual([card["nmID"] for card in server.wb_snapshot_cards_from_row(row)], [456])
        self.assertEqual(server.get_card_draft(portal_id, "123", self.owner), draft)

    def test_wb_token_rotation_during_lookup_rejects_the_stale_replacement(self):
        snapshot = {"cards": [{"nmID": 123}, {"nmID": 456}], "stats": {}}
        portal_id = self.create_wb(snapshot)

        def rotate_key_during_fetch(*args, **kwargs):
            server.replace_wb_token_for_portal(portal_id, "replacement-seller-key-123456789", snapshot)
            return snapshot

        with patch.object(server, "fetch_wb_cards", side_effect=rotate_key_during_fetch):
            with self.assertRaisesRegex(ValueError, "selected_cards_changed"):
                self.change_cards(portal_id, "456", ["123"])

        row = server.get_portal_row(portal_id)
        self.assertEqual(json.loads(row["selected_ids_json"]), ["123"])
        self.assertEqual([card["nmID"] for card in server.wb_snapshot_cards_from_row(row)], [123])

    def test_removing_last_card_keeps_cabinets_empty_until_another_card_is_added(self):
        ozon_id = self.create_ozon("1001")
        wb_snapshot = {"cards": [{"nmID": 123}, {"nmID": 456}], "stats": {}}
        wb_id = self.create_wb(wb_snapshot)

        for portal_id, remove_key in ((ozon_id, "1001"), (wb_id, "123")):
            with self.subTest(portal_id=portal_id):
                result = self.change_cards(portal_id, remove_keys=[remove_key])
                self.assertEqual((result["added"], result["removed"]), (0, 1))
                self.assertEqual(result["portal"]["realCards"], [])
                self.assertTrue(result["portal"]["canEditSelectedCards"])

        refreshed = server.refresh_ozon_seller_cards(ozon_id, self.owner)
        self.assertEqual(refreshed["portal"]["realCards"], [])
        with patch.object(server, "fetch_wb_cards", return_value=wb_snapshot):
            self.assertEqual(server.fetch_wb_cards_for_portal("fixture", wb_id)["cards"], [])
        server.update_portal_sync_stats(wb_id, wb_snapshot)
        row = server.replace_wb_token_for_portal(wb_id, "fixture-wb-key-order-123456789", wb_snapshot)
        self.assertEqual(server.wb_snapshot_cards_from_row(row), [])

        self.mock.side_effect = fixtures.fake_api([fixtures.product(1), fixtures.product(2)])
        self.assertEqual([card["sku"] for card in self.change_cards(ozon_id, "1002")["portal"]["realCards"]], ["1002"])
        with patch.object(server, "fetch_wb_cards", return_value=wb_snapshot):
            self.assertEqual([card["nmID"] for card in self.change_cards(wb_id, "456")["portal"]["realCards"]], [456])

    def test_foreign_read_only_and_full_cabinets_fail_before_seller_lookup(self):
        portal_id = self.create_ozon("1001")
        self.mock.reset_mock()
        payload = {"addIds": "1002", "removeKeys": ["1001"]}
        for login in ("other", "reader"):
            with self.subTest(login=login):
                self.assertEqual(self.post_composition(portal_id, payload, login)[0], 403)
        with self.assertRaisesRegex(ValueError, "selected_cards_unavailable"):
            self.change_cards(self.portal, "1002", ["1001"])
        self.mock.assert_not_called()
